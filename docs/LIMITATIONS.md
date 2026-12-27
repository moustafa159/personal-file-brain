# Limitations (honest list)

1. **OCR quality**: Tesseract Arabic OCR works well on clean printed screenshots (verified
   on synthetic Arabic/English images) but degrades on handwriting, small fonts, and noisy
   scans. If Tesseract or its `ara` pack is missing, OCR is reported unavailable in the UI.
2. **Scanned PDFs**: pages without a text layer are detected and reported; rendering pages
   to images for OCR is not bundled, so scanned-PDF content is not searchable yet.
3. **Semantic search** can return plausible-but-wrong files; very short cross-lingual
   queries are the weakest case (mitigated by the bilingual glossary). Relevance score is
   a ranking score, not a probability.
4. **Visual search (CLIP)** is optional and not installed; images without readable text are
   findable by filename/metadata only. The UI states this.
5. **Formats**: legacy `.ppt`/`.xls` and Parquet are reported unsupported (convert to
   `.pptx`/`.xlsx`); `.xls` via openpyxl is not reliable, so we refuse rather than guess.
6. **Scale**: cosine search scans chunk vectors in memory; comfortable for personal corpora
   (thousands–tens of thousands of chunks). FAISS is the upgrade path beyond that.
7. **First-run cost**: dependency install plus a one-time ~240 MB model download; indexing
   large folders with OCR takes time (progress + pause/cancel provided).
8. **Evaluation scope**: benchmark numbers come from 14 synthetic files / 17 scored queries.
   They verify the pipeline honestly; they are not a promise about any real collection.
9. Folder picking is paste-a-path (browsers cannot hand local paths to a web page safely);
   the path is validated server-side before indexing.
