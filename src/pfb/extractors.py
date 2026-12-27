"""Modular content extraction. Each extractor returns sections:
[{text, ref, kind}] where ref is a human reference such as "Page 7",
"Sheet: Budget, Row 12", "Slide 3", or "Lines 40-58".
Original files are only read, never modified.
"""
import csv
import io
import json
import mimetypes
import os
import zipfile

DOC_EXTS = {".pdf", ".docx", ".txt", ".md", ".rtf"}
SHEET_EXTS = {".xlsx", ".xls", ".csv", ".tsv", ".parquet"}
SLIDE_EXTS = {".pptx", ".ppt"}
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif"}
CODE_EXTS = {".py", ".js", ".ts", ".html", ".css", ".json", ".yaml", ".yml",
             ".xml", ".sql", ".ipynb", ".java", ".c", ".cpp", ".cs", ".php"}
ARCHIVE_EXTS = {".zip"}
SUPPORTED_EXTS = DOC_EXTS | SHEET_EXTS | SLIDE_EXTS | IMAGE_EXTS | CODE_EXTS | ARCHIVE_EXTS


def category_of(ext):
    ext = ext.lower()
    if ext == ".pdf":
        return "pdf"
    if ext in IMAGE_EXTS:
        return "image"
    if ext in DOC_EXTS:
        return "document"
    if ext in SHEET_EXTS:
        return "spreadsheet"
    if ext in SLIDE_EXTS:
        return "presentation"
    if ext in CODE_EXTS:
        return "code"
    if ext in ARCHIVE_EXTS:
        return "archive"
    return "other"


def mime_of(path):
    return mimetypes.guess_type(path)[0] or "application/octet-stream"


def _read_text(path):
    for enc in ("utf-8-sig", "utf-8", "cp1256", "latin-1"):
        try:
            with open(path, encoding=enc) as f:
                return f.read()
        except (UnicodeDecodeError, LookupError):
            continue
    with open(path, "rb") as f:
        return f.read().decode("utf-8", errors="replace")


def extract_pdf(path, settings, ocr=None):
    from pypdf import PdfReader
    reader = PdfReader(path)
    if reader.is_encrypted:
        raise ValueError("encrypted/password-protected PDF (not bypassed)")
    sections = []
    for i, page in enumerate(reader.pages[: settings.max_pdf_pages], start=1):
        text = (page.extract_text() or "").strip()
        kind = "pdf_text"
        if not text and ocr is not None and ocr.available:
            # Scanned page: render is not available without extra deps, so we
            # honestly mark it instead of pretending OCR ran.
            kind = "pdf_scanned_no_text"
        if text:
            sections.append({"text": text, "ref": f"Page {i}", "kind": kind})
    if not sections:
        raise ValueError("no extractable text in PDF (scanned images need OCR rendering)")
    return sections


def extract_docx(path, settings):
    import docx
    doc = docx.Document(path)
    sections, current, heading = [], [], "Document"
    def flush():
        if current:
            sections.append({"text": "\n".join(current), "ref": heading, "kind": "docx"})
    for p in doc.paragraphs:
        if p.style and p.style.name.lower().startswith("heading") and p.text.strip():
            flush(); current = []; heading = p.text.strip()[:80]
        if p.text.strip():
            current.append(p.text.strip())
    flush()
    for ti, table in enumerate(doc.tables, start=1):
        rows = [" | ".join(c.text.strip() for c in r.cells) for r in table.rows]
        rows = [r for r in rows if r.strip(" |")]
        if rows:
            sections.append({"text": "\n".join(rows), "ref": f"Table {ti}", "kind": "docx_table"})
    if not sections:
        raise ValueError("no text in DOCX")
    return sections


def extract_spreadsheet(path, settings):
    ext = os.path.splitext(path)[1].lower()
    sections = []
    if ext in (".csv", ".tsv"):
        text = _read_text(path)
        delim = "\t" if ext == ".tsv" else None
        if delim is None:
            try:
                delim = csv.Sniffer().sniff(text[:4096]).delimiter
            except Exception:
                delim = ","
        rows = list(csv.reader(io.StringIO(text), delimiter=delim))
        if not rows:
            raise ValueError("empty spreadsheet")
        header = " | ".join(rows[0])
        body = [f"Row {i}: " + " | ".join(r) for i, r in enumerate(rows[1:], start=2)]
        sections.append({"text": header + "\n" + "\n".join(body),
                         "ref": "Sheet: CSV", "kind": "sheet"})
        return sections
    if ext == ".parquet":
        raise ValueError("parquet indexing requires optional pyarrow (not installed)")
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    for ws in wb.worksheets:
        lines = []
        for i, row in enumerate(ws.iter_rows(values_only=True), start=1):
            vals = ["" if v is None else str(v) for v in row]
            if any(v.strip() for v in vals):
                lines.append(f"Row {i}: " + " | ".join(vals))
            if len(lines) > 5000:
                break
        if lines:
            sections.append({"text": "\n".join(lines),
                             "ref": f"Sheet: {ws.title}", "kind": "sheet"})
    wb.close()
    if not sections:
        raise ValueError("no cell text in spreadsheet")
    return sections


def extract_pptx(path, settings):
    from pptx import Presentation
    prs = Presentation(path)
    sections = []
    for i, slide in enumerate(prs.slides, start=1):
        texts = []
        for shape in slide.shapes:
            if shape.has_text_frame and shape.text.strip():
                texts.append(shape.text.strip())
            if shape.has_table:
                for r in shape.table.rows:
                    texts.append(" | ".join(c.text.strip() for c in r.cells))
        if texts:
            sections.append({"text": "\n".join(texts), "ref": f"Slide {i}", "kind": "slide"})
    if not sections:
        raise ValueError("no text in presentation")
    return sections


def extract_code(path, settings):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".ipynb":
        data = json.loads(_read_text(path))
        sections = []
        for i, cell in enumerate(data.get("cells", []), start=1):
            src = "".join(cell.get("source", []))
            if src.strip():
                sections.append({"text": src, "ref": f"Cell {i}", "kind": "notebook"})
        if not sections:
            raise ValueError("empty notebook")
        return sections
    text = _read_text(path)
    lines = text.splitlines()
    sections = []
    step = 60
    for start in range(0, max(len(lines), 1), step):
        chunk = "\n".join(lines[start:start + step])
        if chunk.strip():
            sections.append({"text": chunk,
                             "ref": f"Lines {start + 1}-{min(start + step, len(lines))}",
                             "kind": "code"})
    if not sections:
        raise ValueError("empty code file")
    return sections


def extract_image(path, settings, ocr=None):
    from PIL import Image
    with Image.open(path) as img:
        img.verify()
    with Image.open(path) as img:
        size = f"{img.width}x{img.height}"
        fmt = img.format or ""
    sections = [{"text": f"Image {os.path.basename(path)} {fmt} {size}",
                 "ref": "Image metadata", "kind": "image_metadata"}]
    if ocr is not None and ocr.available:
        text, conf = ocr.extract(path)
        if text.strip():
            sections.append({"text": text, "ref": "OCR text", "kind": "ocr",
                             "ocr_confidence": conf})
    return sections


def extract_zip(path, settings):
    sections = []
    total = 0
    with zipfile.ZipFile(path) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            name = info.filename
            # Zip-slip / traversal guard: never write members to disk; we only
            # read text members in memory, and reject escaping names outright.
            if name.startswith("/") or ".." in name.replace("\\", "/").split("/"):
                sections.append({"text": f"Skipped unsafe archive member: {name}",
                                 "ref": "Archive", "kind": "archive_warning"})
                continue
            total += info.file_size
            if total > settings.max_archive_mb * 1024 * 1024:
                raise ValueError("archive uncompressed size exceeds limit (zip-bomb guard)")
            ext = os.path.splitext(name)[1].lower()
            if ext in (".txt", ".md", ".csv", ".json", ".py", ".js", ".html", ".xml", ".yaml", ".yml"):
                if info.file_size > 2 * 1024 * 1024:
                    continue
                raw = zf.read(info)
                text = raw.decode("utf-8", errors="replace")
                if text.strip():
                    sections.append({"text": text, "ref": f"Archive member: {name}",
                                     "kind": "archive_text"})
            else:
                sections.append({"text": f"Archive member: {name}",
                                 "ref": "Archive listing", "kind": "archive_listing"})
    if not sections:
        raise ValueError("empty archive")
    return sections


def extract(path, settings, ocr=None):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".pdf":
        sections = extract_pdf(path, settings, ocr)
    elif ext == ".docx":
        sections = extract_docx(path, settings)
    elif ext in SHEET_EXTS:
        sections = extract_spreadsheet(path, settings)
    elif ext in SLIDE_EXTS:
        if ext == ".ppt":
            raise ValueError("legacy .ppt not supported; convert to .pptx")
        sections = extract_pptx(path, settings)
    elif ext in IMAGE_EXTS:
        sections = extract_image(path, settings, ocr)
    elif ext in ARCHIVE_EXTS:
        sections = extract_zip(path, settings)
    elif ext in CODE_EXTS:
        sections = extract_code(path, settings)
    elif ext in (".txt", ".md", ".rtf"):
        text = _read_text(path)
        if ext == ".rtf":
            import re
            text = re.sub(r"\\[a-z]+-?\d* ?|[{}]", " ", text)
        if not text.strip():
            raise ValueError("empty text file")
        sections = [{"text": text, "ref": "Document", "kind": "text"}]
    else:
        raise ValueError(f"unsupported format: {ext or 'no extension'}")
    # Global extracted-text cap.
    budget = settings.max_extracted_chars
    out = []
    for s in sections:
        if budget <= 0:
            break
        s = dict(s)
        s["text"] = s["text"][:budget]
        budget -= len(s["text"])
        out.append(s)
    return out
