# Architecture

## Pipeline
Folder (user-selected) → scan with sensitive-dir pruning → per-file extraction
(PDF/DOCX/sheet/slide/code/image-OCR/ZIP) → sections with refs (Page/Sheet/Slide/Lines)
→ overlapping chunks → Arabic-normalized copy + original text → SQLite (files, chunks,
FTS5) + float32 embedding BLOBs → hybrid retrieval (BM25 + cosine + metadata) →
RRF fusion → best chunk per file → explainable result cards.

## Key decisions
- **Flask + vanilla JS** instead of FastAPI/React: one dependency-light process that
  installs reliably on older Windows Pythons (3.10–3.12) and starts fast.
- **fastembed ONNX MiniLM** instead of sentence-transformers/PyTorch or BGE-M3:
  CPU-friendly, ~240 MB cache, Arabic+English in one 384-dim space, no GPU needed.
- **SQLite for everything** (metadata, FTS5 BM25, vectors): single transactional store,
  WAL mode, schema versioning in `meta`, restart persistence, trivial backup/delete.
  Cosine over BLOBs with NumPy is O(chunks) per query — fine for personal corpora
  (measured median hybrid latency 7.8 ms on the sample set); FAISS is the documented
  upgrade path if a corpus grows to hundreds of thousands of chunks.
- **RRF fusion** (k=60, metadata weight 0.7): rank-based, no score calibration needed,
  each signal's contribution stays explainable. Exact phrase/identifier matches get a
  transparent multiplier and an "Exact match" label.
- **Bilingual query expansion**: a small curated Arabic↔English glossary expands short
  queries (سكرين→screenshot, تسجيل الدخول→login) because cross-lingual embeddings alone
  were measurably weak on very short queries in our evaluation.
- **Background indexer thread** with pause/resume/cancel events; per-file try/except so
  one corrupted file never stops indexing; progress is polled by the UI.
- **Windows launcher**: `run.bat` → venv + deps + OCR check → `pythonw run.py`
  (background, no console to babysit) → browser opens; `stop.bat` kills via PID file.
  We do not claim a foreground console "closes itself"; the server is a background process
  with a visible stop method.

## Data model
`folders(id,path,status)`, `files(id,folder_id,path,name,ext,category,mime,size,mtime,
ctime,sha256,status,error)`, `chunks(id,file_id,ref,kind,text,normalized,embedding)`,
`chunks_fts(normalized)` FTS5, `history`, `meta` (schema version + settings).
Original text and normalized text are separate columns; normalization never destroys source.
