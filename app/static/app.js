const $ = (id) => document.getElementById(id);
let latestRows = [];

async function checkHealth(){
  try{
    const r = await fetch('/api/health');
    const h = await r.json();
    const status = $('status');
    if(h.model_loaded){
      status.textContent = '● Model ready · CPU inference';
      status.classList.remove('error');
      $('predictBtn').disabled = false;
      $('modelFacts').innerHTML = `
        <div><span>Model</span><b>${escapeHtml(h.model_type)}</b></div>
        <div><span>Threshold</span><b>${Number(h.threshold).toFixed(2)}</b></div>
        <div><span>Input window</span><b>${h.length_range[0]}–${h.length_range[1]} nt</b></div>`;
    } else {
      status.textContent = '● Model artifact not loaded';
      status.classList.add('error');
      $('predictBtn').disabled = true;
      $('modelFacts').textContent = h.message || 'Model artifact not available.';
    }
  }catch(e){
    $('status').textContent = '● Backend unavailable';
    $('status').classList.add('error');
    $('predictBtn').disabled = true;
  }
}

function updateFileName(){
  $('filename').textContent = $('fileInput').files[0]?.name || 'No file selected';
}
$('sequenceInput').addEventListener('input', ()=>{
  $('charCount').textContent = `${$('sequenceInput').value.length.toLocaleString()} chars`;
});
$('fileInput').addEventListener('change', updateFileName);

const dropzone = $('dropzone');
['dragenter','dragover'].forEach(name => dropzone.addEventListener(name, e=>{
  e.preventDefault(); e.stopPropagation(); dropzone.classList.add('dragover');
}));
['dragleave','drop'].forEach(name => dropzone.addEventListener(name, e=>{
  e.preventDefault(); e.stopPropagation(); dropzone.classList.remove('dragover');
}));
dropzone.addEventListener('drop', e=>{
  const file = e.dataTransfer?.files?.[0];
  if(!file) return;
  const transfer = new DataTransfer();
  transfer.items.add(file);
  $('fileInput').files = transfer.files;
  updateFileName();
});

$('clearBtn').addEventListener('click', ()=>{
  $('sequenceInput').value=''; $('fileInput').value=''; updateFileName();
  $('charCount').textContent='0 chars'; latestRows=[]; $('downloadBtn').disabled=true;
  $('tableBody').innerHTML='<tr><td colspan="7" class="empty">Submit sequences to generate predictions.</td></tr>';
  $('totalCount').textContent='—'; $('validCount').textContent='—'; $('candidateCount').textContent='—';
});

function badge(row){
  if(row.status !== 'valid') return '<span class="badge invalid">not scored</span>';
  return row.prediction === 'piRNA-like candidate'
    ? '<span class="badge high">piRNA-like candidate</span>'
    : '<span class="badge low">below threshold</span>';
}
function renderRows(rows){
  latestRows = rows;
  $('tableBody').innerHTML = rows.map(r=>`
    <tr>
      <td>${escapeHtml(r.id)}</td>
      <td class="seq">${escapeHtml(r.sequence)}</td>
      <td>${r.length}</td>
      <td>${Number.isFinite(r.gc_percent) ? r.gc_percent.toFixed(1) : '—'}</td>
      <td>${r.score === null ? '—' : Number(r.score).toFixed(4)}</td>
      <td>${badge(r)}</td>
      <td>${r.status === 'valid' ? 'pass' : escapeHtml(r.reason)}</td>
    </tr>`).join('');
  $('downloadBtn').disabled = rows.length===0;
}
function escapeHtml(v){return String(v).replace(/[&<>\'"]/g, c=>({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[c]));}
function downloadCsv(){
  if(!latestRows.length) return;
  const fields=['id','sequence','length','gc_percent','status','reason','score','threshold','prediction','confidence_band'];
  const esc = x => `"${String(x ?? '').replace(/"/g,'""')}"`;
  const csv=[fields.join(','), ...latestRows.map(r=>fields.map(f=>esc(r[f])).join(','))].join('\n');
  const blob=new Blob([csv],{type:'text/csv;charset=utf-8'}); const url=URL.createObjectURL(blob);
  const a=document.createElement('a'); a.href=url; a.download='pirna_cnn_predictions.csv'; a.click(); URL.revokeObjectURL(url);
}
$('downloadBtn').addEventListener('click',downloadCsv);

$('predictBtn').addEventListener('click', async ()=>{
  const btn=$('predictBtn'); btn.disabled=true; btn.textContent='Scoring…';
  try{
    const fd=new FormData(); const f=$('fileInput').files[0]; if(f) fd.append('file',f);
    const pasted=$('sequenceInput').value; if(pasted.trim()) fd.append('pasted',pasted);
    const r=await fetch('/api/predict',{method:'POST',body:fd});
    const data=await r.json().catch(()=>({detail:`Request failed (${r.status}).`}));
    if(!r.ok) throw new Error(data.detail || 'Prediction failed.');
    $('totalCount').textContent=data.total; $('validCount').textContent=data.valid; $('candidateCount').textContent=data.candidates;
    renderRows(data.rows);
  }catch(e){ alert(e.message); }
  finally{ btn.innerHTML='Predict candidates <span>→</span>'; await checkHealth(); }
});

checkHealth();
