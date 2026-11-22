from __future__ import annotations

import csv
import io
import json
import math
import os
import re
from pathlib import Path
from typing import List, Dict, Tuple, Optional

import numpy as np
import torch
import torch.nn as nn
from fastapi import FastAPI, File, UploadFile, Form, HTTPException
from fastapi.responses import HTMLResponse, StreamingResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

BASE_DIR = Path(__file__).resolve().parent.parent
MODEL_DIR = Path(os.getenv("PIRNA_MODEL_DIR", BASE_DIR / "model"))
STATIC_DIR = BASE_DIR / "app" / "static"
MAX_UPLOAD_BYTES = int(os.getenv("PIRNA_MAX_UPLOAD_BYTES", str(2 * 1024 * 1024)))
MAX_SEQUENCES = int(os.getenv("PIRNA_MAX_SEQUENCES", "1000"))
MAX_PASTE_CHARS = int(os.getenv("PIRNA_MAX_PASTE_CHARS", "100000"))

# Keep CPU inference predictable on small hosting instances.
torch.set_num_threads(max(1, int(os.getenv("PIRNA_TORCH_THREADS", "1"))))

app = FastAPI(title="piRNA-CNN | Human piRNA Candidate Prioritization", version="1.1.0")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


class PiRNACNN(nn.Module):
    def __init__(self, filters1: int, filters2: int, kernel_size: int, dropout: float):
        super().__init__()
        self.conv1 = nn.Conv1d(5, filters1, kernel_size, padding="same")
        self.bn1 = nn.BatchNorm1d(filters1)
        self.conv2 = nn.Conv1d(filters1, filters2, kernel_size, padding="same")
        self.bn2 = nn.BatchNorm1d(filters2)
        self.pool = nn.MaxPool1d(2)
        self.dropout = nn.Dropout(dropout)
        self.gap = nn.AdaptiveAvgPool1d(1)
        self.fc = nn.Linear(filters2, 1)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        x = self.conv1(x)
        x = torch.relu(self.bn1(x))
        x = self.pool(x)
        x = self.conv2(x)
        x = torch.relu(self.bn2(x))
        x = self.pool(x)
        self.feature_maps = x
        x = self.gap(x).squeeze(-1)
        x = self.dropout(x)
        return self.fc(x).squeeze(1)


def load_artifacts() -> Tuple[Optional[PiRNACNN], Dict, Optional[float], str]:
    meta_path = MODEL_DIR / "model_metadata.json"
    cfg_path = MODEL_DIR / "config.json"
    threshold_path = MODEL_DIR / "threshold.txt"
    model_path = MODEL_DIR / "model.pt"

    if not model_path.exists():
        return None, {}, None, "Model artifact not found. Train piRNA-CNN v2 first and copy its model/ directory here."

    try:
        cfg = json.loads(cfg_path.read_text(encoding="utf-8")) if cfg_path.exists() else {}
        meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
        threshold = float(threshold_path.read_text(encoding="utf-8").strip()) if threshold_path.exists() else 0.46

        model = PiRNACNN(
            filters1=int(cfg.get("filters1", 48)),
            filters2=int(cfg.get("filters2", 96)),
            kernel_size=int(cfg.get("kernel_size", 5)),
            dropout=float(cfg.get("dropout", 0.35)),
        )
        # The shipped artifact is a plain state_dict; weights_only avoids
        # executing arbitrary pickle payloads while loading model weights.
        state = torch.load(model_path, map_location="cpu", weights_only=True)
        model.load_state_dict(state)
        model.eval()
        meta = {**cfg, **meta}
        return model, meta, threshold, "ok"
    except Exception as exc:
        return None, {}, None, f"Could not load model artifact: {exc}"


MODEL, MODEL_META, MODEL_THRESHOLD, MODEL_STATUS = load_artifacts()


def normalize_sequence(raw: str) -> str:
    # Preserve evidence: remove only whitespace, not biological characters.
    return re.sub(r"\s+", "", raw).upper()


def parse_fasta(text: str) -> List[Tuple[str, str]]:
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        return []
    if not text.startswith(">"):
        # Allow plain sequences, one per line.
        records = []
        for i, line in enumerate(text.splitlines(), start=1):
            line = normalize_sequence(line)
            if line:
                records.append((f"seq_{i}", line))
        return records

    records: List[Tuple[str, str]] = []
    current_id: Optional[str] = None
    chunks: List[str] = []
    for line in text.splitlines():
        if line.startswith(">"):
            if current_id is not None:
                records.append((current_id, normalize_sequence("".join(chunks))))
            current_id = line[1:].strip() or f"seq_{len(records)+1}"
            chunks = []
        else:
            chunks.append(line.strip())
    if current_id is not None:
        records.append((current_id, normalize_sequence("".join(chunks))))
    return records


def encode_sequence(seq: str, max_len: int) -> np.ndarray:
    base_to_idx = {"A": 0, "T": 1, "C": 2, "G": 3}
    x = np.zeros((5, max_len), dtype=np.float32)
    for i, nt in enumerate(seq[:max_len]):
        x[base_to_idx[nt], i] = 1.0
        x[4, i] = 1.0
    return x


def qc_record(seq_id: str, seq: str, min_len: int, max_len: int) -> Dict:
    invalid = sorted(set(seq) - set("ATCG"))
    gc = ((seq.count("G") + seq.count("C")) / len(seq)) if seq else math.nan
    gc_pct = gc * 100 if not math.isnan(gc) else math.nan
    if not seq:
        return {"id": seq_id, "sequence": seq, "length": 0, "gc_percent": None, "status": "invalid", "reason": "empty sequence"}
    if invalid:
        return {"id": seq_id, "sequence": seq, "length": len(seq), "gc_percent": gc_pct, "status": "invalid", "reason": f"unsupported base(s): {','.join(invalid)}"}
    if not (min_len <= len(seq) <= max_len):
        return {"id": seq_id, "sequence": seq, "length": len(seq), "gc_percent": gc_pct, "status": "invalid", "reason": f"length must be {min_len}-{max_len} nt"}
    return {"id": seq_id, "sequence": seq, "length": len(seq), "gc_percent": round(gc_pct, 3), "status": "valid", "reason": ""}


def predict_rows(records: List[Tuple[str, str]]) -> List[Dict]:
    if MODEL is None:
        raise HTTPException(status_code=503, detail=MODEL_STATUS)
    min_len = int(MODEL_META.get("min_len", 24))
    max_len = int(MODEL_META.get("max_len", 32))
    threshold = float(MODEL_THRESHOLD if MODEL_THRESHOLD is not None else 0.46)
    rows = [qc_record(i, s, min_len, max_len) for i, s in records]
    valid = [r for r in rows if r["status"] == "valid"]
    if valid:
        x = np.stack([encode_sequence(r["sequence"], max_len) for r in valid], axis=0)
        with torch.no_grad():
            logits = MODEL(torch.tensor(x, dtype=torch.float32))
            probs = torch.sigmoid(logits).cpu().numpy()
        for r, p in zip(valid, probs):
            p = float(p)
            r["score"] = round(p, 6)
            r["threshold"] = threshold
            r["prediction"] = "piRNA-like candidate" if p >= threshold else "below threshold"
            r["confidence_band"] = "high" if p >= 0.80 or p < 0.20 else "intermediate"
    for r in rows:
        r.setdefault("score", None)
        r.setdefault("threshold", threshold)
        r.setdefault("prediction", "not scored")
        r.setdefault("confidence_band", "not scored")
    return rows


def rows_to_csv(rows: List[Dict]) -> str:
    fields = ["id", "sequence", "length", "gc_percent", "status", "reason", "score", "threshold", "prediction", "confidence_band"]
    buff = io.StringIO()
    writer = csv.DictWriter(buff, fieldnames=fields)
    writer.writeheader()
    writer.writerows(rows)
    return buff.getvalue()


@app.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    return HTMLResponse((STATIC_DIR / "index.html").read_text(encoding="utf-8"))


@app.get("/api/health")
def health() -> JSONResponse:
    return JSONResponse({
        "status": "ok" if MODEL is not None else "model_missing",
        "model_loaded": MODEL is not None,
        "message": MODEL_STATUS,
        "threshold": MODEL_THRESHOLD,
        "max_upload_bytes": MAX_UPLOAD_BYTES,
        "max_sequences": MAX_SEQUENCES,
        "length_range": [int(MODEL_META.get("min_len", 24)), int(MODEL_META.get("max_len", 33))],
        "model_type": MODEL_META.get("model_type", "PiRNACNN")
    }, status_code=200 if MODEL is not None else 503)


@app.post("/api/predict")
async def predict(
    file: Optional[UploadFile] = File(default=None),
    pasted: Optional[str] = Form(default=None),
) -> JSONResponse:
    if MODEL is None:
        raise HTTPException(status_code=503, detail=MODEL_STATUS)
    if file is None and not pasted:
        raise HTTPException(status_code=400, detail="Provide a FASTA file or paste one or more sequences.")

    chunks = []
    if file is not None:
        data = await file.read(MAX_UPLOAD_BYTES + 1)
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail=f"File too large. Maximum is {MAX_UPLOAD_BYTES // (1024*1024)} MB.")
        chunks.append(data.decode("utf-8", errors="replace"))
    if pasted:
        if len(pasted) > MAX_PASTE_CHARS:
            raise HTTPException(status_code=413, detail=f"Pasted input too large. Maximum is {MAX_PASTE_CHARS:,} characters.")
        chunks.append(pasted)

    text = "\n".join(chunks)
    records = parse_fasta(text)
    if not records:
        raise HTTPException(status_code=400, detail="No sequences were detected.")
    if len(records) > MAX_SEQUENCES:
        raise HTTPException(status_code=413, detail=f"Too many sequences. Maximum is {MAX_SEQUENCES} per request.")

    rows = predict_rows(records)
    valid = sum(r["status"] == "valid" for r in rows)
    candidates = sum(r.get("prediction") == "piRNA-like candidate" for r in rows)
    return JSONResponse({
        "model": MODEL_META.get("model_type", "PiRNACNN"),
        "threshold": MODEL_THRESHOLD,
        "total": len(rows),
        "valid": valid,
        "candidates": candidates,
        "rows": rows,
        "notice": "Scores rank similarity to the model's learned piRNA-associated sequence patterns; they are not biological posterior probabilities or experimental confirmations."
    })


@app.post("/api/predict.csv")
async def predict_csv(file: UploadFile = File(...)) -> StreamingResponse:
    if MODEL is None:
        raise HTTPException(status_code=503, detail=MODEL_STATUS)
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail=f"File too large. Maximum is {MAX_UPLOAD_BYTES // (1024*1024)} MB.")
    records = parse_fasta(data.decode("utf-8", errors="replace"))
    if len(records) > MAX_SEQUENCES:
        raise HTTPException(status_code=413, detail=f"Too many sequences. Maximum is {MAX_SEQUENCES} per request.")
    rows = predict_rows(records)
    content = rows_to_csv(rows).encode("utf-8")
    return StreamingResponse(
        io.BytesIO(content),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=pirna_cnn_predictions.csv"}
    )
