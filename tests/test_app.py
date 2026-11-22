from fastapi.testclient import TestClient

from app.main import app, MODEL

client = TestClient(app)


def test_home_page_loads():
    response = client.get("/")
    assert response.status_code == 200
    assert "Using Convolutional Neural Network for Sequence-Based Prioritization of Human piRNA Candidates" in response.text
    assert "Deep Learning for piRNA Prioritization" in response.text


def test_health_reports_loaded_model():
    response = client.get("/api/health")
    assert response.status_code == (200 if MODEL is not None else 503)
    assert response.json()["model_loaded"] is (MODEL is not None)


def test_prediction_returns_valid_score_and_invalid_qc():
    fasta = ">valid_24nt\nATCGATCGATCGATCGATCGATCG\n>invalid_n\nNNNN\n"
    response = client.post("/api/predict", data={"pasted": fasta})
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 2
    assert payload["valid"] == 1
    assert 0.0 <= payload["rows"][0]["score"] <= 1.0
    assert payload["rows"][1]["status"] == "invalid"


def test_empty_fasta_record_is_json_serializable():
    fasta = ">empty_record\n>valid_record\nATCGATCGATCGATCGATCGATCG\n"
    response = client.post("/api/predict", data={"pasted": fasta})
    assert response.status_code == 200
    rows = response.json()["rows"]
    assert rows[0]["status"] == "invalid"
    assert rows[0]["gc_percent"] is None


def test_csv_endpoint():
    response = client.post(
        "/api/predict.csv",
        files={"file": ("candidates.fa", b">candidate\nATCGATCGATCGATCGATCGATCG\n", "text/plain")},
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert "candidate" in response.text
