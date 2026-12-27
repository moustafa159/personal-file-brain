# 🧠 Personal File Brain

**A local-first, multilingual (Arabic + English) semantic search engine for your own files.**
Search documents, PDFs, images, screenshots, spreadsheets, presentations and code by
*meaning* — not just filename:

- «هات السكرين اللي فيها خطأ تسجيل الدخول»
- "the PDF that explains logistic regression"
- «العقد اللي فيه بند الدفع»
- "find the screenshot with the red error message"

Everything runs on your laptop. No cloud, no external AI API, no file ever leaves the device.

## Why filename search is not enough

Windows search mostly matches filenames. You remember *what a file was about* —
"the contract with the payment clause" — not what you named it. Personal File Brain
indexes the **content** of your files (including OCR text inside screenshots) and
retrieves by keyword, meaning, and metadata together, explaining why each result matched.

## Features

- **Hybrid search**: SQLite FTS5/BM25 keyword + multilingual semantic embeddings +
  OCR text + filename/folder metadata, fused with Reciprocal Rank Fusion (RRF).
- **Arabic-first**: Arabic normalization (diacritics, tatweel, alef/hamza, ya/alef-maqsura,
  ta-marbuta, Arabic-Indic digits), a curated bilingual query-expansion glossary, and an
  Arabic RTL premium UI with English toggle and dark/light themes.
- **Explainable results**: snippet with highlighting, page/sheet/slide/line reference,
  and "why this matched" labels. The relevance score is a ranking score, **never a probability**.
- **Privacy by default**: localhost only (`127.0.0.1:5004`), you choose folders explicitly,
  indexing is read-only, sensitive locations (`.env`, `.ssh`, credentials, browser profiles,
  system folders) are excluded by default, and deleting the index never touches originals.
- **Incremental indexing**: mtime/size/SHA-256 change detection, pause/resume/cancel,
  per-file error isolation, duplicate detection (never auto-delete), restart persistence.
- **Honest degradation**: if the embedding model or OCR engine is unavailable, the UI says
  so and search falls back to what actually works. Nothing is faked.

## Supported formats

PDF (page refs), DOCX (headings/tables), TXT/MD/RTF, XLSX/CSV/TSV (sheet + row refs),
PPTX (slide refs), images JPG/PNG/WEBP/BMP/GIF (Arabic+English OCR via Tesseract),
code PY/JS/TS/HTML/CSS/JSON/YAML/XML/SQL/IPYNB (line/cell refs), ZIP (in-memory text
extraction with zip-slip and zip-bomb guards). Legacy `.ppt`/`.xls` and Parquet are
reported as unsupported with a reason instead of failing silently.

## Architecture

```mermaid
flowchart LR
  UI[Arabic RTL Web UI] --> API[Flask API 127.0.0.1:5004]
  API --> IDX[Incremental Indexer]
  IDX --> EXT[Extractors + OCR]
  EXT --> NORM[Arabic Normalizer + Chunker]
  NORM --> DB[(SQLite: metadata + FTS5 + vectors)]
  NORM --> EMB[fastembed ONNX multilingual MiniLM]
  EMB --> DB
  API --> SEARCH[Hybrid Search: BM25 + Semantic + Metadata]
  SEARCH --> RRF[RRF Fusion + Explanations]
  DB --> SEARCH
```

- **Embeddings**: `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`, quantized
  ONNX via fastembed (CPU, no PyTorch, 384-dim, ~240 MB local cache, Apache-2.0 upstream).
  Chosen over BGE-M3/e5-large for laptop CPU size/speed; Arabic+English share one space.
- **Vectors** are float32 BLOBs in SQLite, compared with NumPy cosine. For a personal
  corpus this avoids a native FAISS install on Windows and keeps metadata, FTS and vectors
  in one transactional store that cannot drift apart. The interface allows FAISS later.
- **OCR**: Tesseract with `ara+eng` when installed; status is detected and shown honestly.
- **Visual (CLIP) search** is an optional module, **not installed** in this build; image
  search uses OCR text + metadata and the UI distinguishes the two.

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/PRIVACY.md](docs/PRIVACY.md),
[docs/LIMITATIONS.md](docs/LIMITATIONS.md), and the Arabic guide
[docs/PROJECT_EXPLANATION_AR.md](docs/PROJECT_EXPLANATION_AR.md).

## Windows quick start

1. Install Python 3.11/3.12 (tick *Add python.exe to PATH*).
2. Optional but recommended: install [Tesseract OCR](https://github.com/UB-Mannheim/tesseract/wiki)
   and select the **Arabic** language pack — this enables screenshot text search.
3. Double-click **`run.bat`**. First run creates `.venv`, installs dependencies, starts the
   server in the background (no console window to keep open) and opens
   `http://127.0.0.1:5004`. The semantic model (~240 MB) downloads once on first index/search.
4. Stop anytime with **`stop.bat`**. Later launches are fast.

Linux/macOS: `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt && .venv/bin/python run.py`

## Usage

1. Paste a folder path and add it (nothing is scanned until you choose it), **or** click
   "Try synthetic samples" to index the labelled demo files. The synthetic sample files
   are not committed to this repository; generate them first with
   `python examples/make_samples.py`.
2. Start indexing and watch progress; pause/resume/cancel anytime.
3. Search in Arabic, English, or mixed. Filter by type, sort, open the file/folder, copy path.
4. Review duplicates (inspect only — never auto-deleted) and delete the index anytime.

## Measured benchmark (synthetic samples, actual run)

14 labelled synthetic files (13 indexed, 1 corrupted PDF correctly failed, 1 duplicate
group), 17 scored queries (Arabic/English/mixed/exact-code/OCR/metadata) + 1 no-answer
probe, same queries for every mode. Tesseract 5.3.4 `ara+eng`; semantic model as above.

| Mode | Recall@1 | Recall@5 | Recall@10 | MRR | Median latency | p95 latency |
|---|---:|---:|---:|---:|---:|---:|
| Keyword only | 0.8725 | 0.9804 | 0.9804 | 1.0000 | 0.7 ms | 1.4 ms |
| Semantic only | 0.7549 | 1.0000 | 1.0000 | 0.9314 | 6.5 ms | 73.6 ms |
| **Hybrid** | **0.8725** | **1.0000** | **1.0000** | **1.0000** | 7.8 ms | 75.1 ms |

Indexing the 13 files took **7.8 s** with the model already cached (OCR + embeddings
included); the one-time model download took ~105 s on our connection. Index size:
**865,016 bytes**. Reproduce with `python scripts/benchmark.py` (writes `artifacts/benchmark.json`).
These are small synthetic-set numbers, not a claim about your real files.

## Testing

```bash
pip install -r requirements-dev.txt
python -m pytest tests/ -q
```

**30 passed, 0 failed, 0 skipped** in our environment (extraction, Arabic normalization,
chunking, hashing/duplicates, incremental indexing, DB/FTS consistency, hybrid ranking,
filters/sorting, path validation, API flow, index-deletion safety, pause/resume/cancel,
corrupted files, empty folders, Arabic filenames, OCR and embedding paths).

## Configuration

`configs/settings.yaml`: max file size/pages/archive size, OCR/semantic toggles, chunking,
history. Runtime toggles in the UI Settings panel persist in the local index DB.

## Limitations

- Arabic OCR on handwriting or low-quality scans is imperfect; OCR confidence is shown when available.
- Scanned PDFs without a text layer are reported, not OCR-rendered (no PDF renderer bundled).
- Semantic search can return plausible-but-wrong matches; explanations show the match type.
- Very short cross-lingual queries are weaker; the bilingual glossary mitigates common terms.
- CLIP visual search is not installed; images without readable text match by filename/metadata.
- Parquet and legacy `.ppt`/`.xls` are not indexed (reported with reason).

## Roadmap

Optional CLIP visual search, scanned-PDF OCR rendering, folder watching, FAISS backend for
very large corpora, and a packaged Windows installer.

## License

MIT — see [LICENSE](LICENSE). The embedding model is Apache-2.0 (upstream
sentence-transformers); Tesseract is Apache-2.0. Sample files are synthetic.
