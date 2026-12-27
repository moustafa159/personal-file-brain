import os
import time
import zipfile

import pytest

from pfb.config import Settings
from pfb.embeddings import EmbeddingEngine
from pfb import extractors
from pfb.indexer import Indexer, chunk_sections, sha256_of
from pfb.normalize import normalize, tokenize
from pfb.ocr import OCREngine
from pfb.search import SearchEngine, expand_query
from pfb.security import is_sensitive, is_within, safe_join
from pfb.store import Store
import make_samples


@pytest.fixture()
def samples(tmp_path):
    target = tmp_path / "samples"
    make_samples.build(str(target))
    return target


@pytest.fixture()
def indexed(tmp_path, samples):
    settings = Settings()
    store = Store(str(tmp_path / "index.db"))
    ocr = OCREngine()
    # Keyword/OCR path tested without downloading the embedding model;
    # semantic path has its own test that skips if model unavailable.
    embedder = EmbeddingEngine(enabled=False)
    folder = store.add_folder(str(samples))
    indexer = Indexer(store, settings, ocr, embedder)
    indexer.start(folder["id"])
    indexer.wait(120)
    engine = SearchEngine(store, settings, embedder)
    yield store, settings, indexer, engine, folder, samples
    store.close()


# --- normalization -------------------------------------------------------
def test_arabic_normalization():
    assert normalize("السَّلَامُ عَلَيْكُم") == "السلام عليكم"
    assert normalize("إلى المدرسةـــ ١٢٣") == "الي المدرسه 123"
    assert normalize("أحمد إبراهيم آدم") == "احمد ابراهيم ادم"
    assert tokenize("Error ERR-404 في الدخول") == ["error", "err-404", "في", "الدخول"]


def test_query_expansion_bilingual():
    tokens, extra = expand_query("خطأ تسجيل الدخول")
    assert "error" in extra and "login" in extra


# --- security -------------------------------------------------------------
def test_sensitive_exclusions():
    assert is_sensitive("/home/u/.ssh/id_rsa")
    assert is_sensitive("/home/u/project/.env")
    assert is_sensitive("/home/u/AppData/Local/Google/Chrome/User Data/Login Data")
    assert not is_sensitive("/home/u/Documents/report.pdf")


def test_path_validation():
    assert is_within("/a/b/c.txt", ["/a/b"])
    assert not is_within("/a/other/c.txt", ["/a/b"])
    assert not is_within("/a/b/../secret", ["/a/b"])
    assert safe_join("/tmp/x", "../evil.txt") is None
    assert safe_join("/tmp/x", "ok.txt") == "/tmp/x/ok.txt"


# --- extraction -----------------------------------------------------------
def test_pdf_page_refs(samples):
    sections = extractors.extract(str(samples / "machine-learning-notes.pdf"), Settings())
    refs = [s["ref"] for s in sections]
    assert "Page 3" in refs
    assert any("logistic regression" in s["text"].lower() for s in sections)


def test_docx_and_spreadsheet_and_pptx(samples):
    s = Settings()
    docx_sections = extractors.extract(str(samples / "project-report-تقرير.docx"), s)
    assert any("معمارية" in x["text"] for x in docx_sections)
    sheet = extractors.extract(str(samples / "trip-budget.xlsx"), s)
    assert any("Sheet: Budget" in x["ref"] and "Hotel" in x["text"] for x in sheet)
    slides = extractors.extract(str(samples / "presentation.pptx"), s)
    assert [x["ref"] for x in slides] == ["Slide 1", "Slide 2"]


def test_code_line_refs(samples):
    sections = extractors.extract(str(samples / "planner.py"), Settings())
    assert sections[0]["ref"].startswith("Lines 1-")
    assert "build_itinerary" in sections[0]["text"]


def test_zip_traversal_guard(samples):
    sections = extractors.extract(str(samples / "archive.zip"), Settings())
    assert any("hotel booking" in s["text"] for s in sections)
    assert any("unsafe" in s["text"] for s in sections)


def test_corrupted_pdf_raises(samples):
    with pytest.raises(Exception):
        extractors.extract(str(samples / "corrupted.pdf"), Settings())


def test_ocr_status_and_extraction(samples):
    ocr = OCREngine()
    status = ocr.status()
    assert "available" in status and "languages" in status
    if not ocr.available:
        pytest.skip("tesseract not installed in this environment")
    text, conf = ocr.extract(str(samples / "login-error-screenshot.png"))
    assert "ERR-404" in text
    if ocr.arabic_available:
        text_ar, _ = ocr.extract(str(samples / "شهادة-تقدير.png"))
        assert "شهادة" in text_ar or "تقدير" in text_ar


def test_ocr_unavailable_path():
    ocr = OCREngine(enabled=False)
    assert ocr.available is False
    assert ocr.extract("/nonexistent.png") == ("", None)
    assert ocr.status()["note"]


def test_embedding_unavailable_path():
    emb = EmbeddingEngine(enabled=False)
    assert emb.available is False
    assert emb.embed(["hello"]) is None
    assert "unavailable" in emb.status()["note"].lower()


# --- chunking / hashing -----------------------------------------------------
def test_chunking_preserves_ref():
    settings = Settings(chunk_chars=100, chunk_overlap=20)
    chunks = chunk_sections([{"text": "word " * 100, "ref": "Page 7", "kind": "pdf_text"}], settings)
    assert len(chunks) > 1
    assert all(c["ref"].startswith("Page 7") for c in chunks)


def test_hashing_and_duplicates(indexed):
    store, *_ = indexed
    dups = store.duplicates()
    assert len(dups) == 1
    assert dups[0]["copies"] == 2
    assert dups[0]["wasted_bytes"] > 0


# --- indexing ---------------------------------------------------------------
def test_indexing_counts_and_error_isolation(indexed):
    store, settings, indexer, engine, folder, samples = indexed
    assert indexer.progress["indexed"] == 13
    assert indexer.progress["failed"] == 1  # corrupted.pdf, others still indexed
    dash = store.dashboard()
    assert dash["total_files"] == 13
    assert dash["pdfs"] == 1 and dash["images"] == 3


def test_incremental_indexing(indexed):
    store, settings, indexer, engine, folder, samples = indexed
    indexer.start(folder["id"]); indexer.wait(120)
    assert indexer.progress["indexed"] == 0
    assert indexer.progress["skipped_unchanged"] >= 13
    # Modify one file -> only it re-indexes.
    target = samples / "عقد-العمل.md"
    target.write_text(target.read_text(encoding="utf-8") + "\nبند جديد عن المكافآت.\n",
                      encoding="utf-8")
    os.utime(target, (time.time() + 2, time.time() + 2))
    indexer.start(folder["id"]); indexer.wait(120)
    assert indexer.progress["indexed"] == 1
    out = engine.search("المكافآت", mode="keyword")
    assert out["results"] and out["results"][0]["name"] == "عقد-العمل.md"


def test_deleted_file_marked_missing(indexed):
    store, settings, indexer, engine, folder, samples = indexed
    os.remove(samples / "sales-data.csv")
    indexer.start(folder["id"]); indexer.wait(120)
    assert store.dashboard()["missing_files"] == 1
    out = engine.search("coffee revenue", mode="keyword")
    assert all(r["name"] != "sales-data.csv" for r in out["results"])


def test_empty_folder(tmp_path):
    empty = tmp_path / "empty"; empty.mkdir()
    store = Store(str(tmp_path / "i.db"))
    folder = store.add_folder(str(empty))
    indexer = Indexer(store, Settings(), OCREngine(enabled=False),
                      EmbeddingEngine(enabled=False))
    indexer.start(folder["id"]); indexer.wait(30)
    assert indexer.progress["state"] == "done"
    assert indexer.progress["indexed"] == 0
    store.close()


def test_pause_resume_cancel(tmp_path, samples):
    store = Store(str(tmp_path / "i.db"))
    folder = store.add_folder(str(samples))
    indexer = Indexer(store, Settings(), OCREngine(enabled=False),
                      EmbeddingEngine(enabled=False))
    assert indexer.start(folder["id"]) is True
    indexer.pause(); indexer.resume(); indexer.cancel()
    indexer.wait(60)
    assert indexer.progress["state"] in ("cancelled", "done")
    store.close()


def test_delete_index_keeps_originals(indexed):
    store, settings, indexer, engine, folder, samples = indexed
    before = sorted(os.listdir(samples))
    store.delete_index()
    assert sorted(os.listdir(samples)) == before
    assert store.dashboard()["total_files"] == 0


def test_db_vector_consistency(indexed):
    store, *_ = indexed
    chunks = store.all_chunks_with_files()
    assert chunks
    # Every FTS row points at a real chunk and vice versa.
    fts_ids = {r[0] for r in store.conn.execute("SELECT rowid FROM chunks_fts")}
    assert fts_ids == {c["chunk_id"] for c in chunks}


# --- search -----------------------------------------------------------------
def test_keyword_arabic_search(indexed):
    *_, engine, folder, samples = indexed
    out = engine.search("ميزانية الرحلة", mode="keyword")
    assert out["results"][0]["name"].startswith("ميزانية-الرحلة")
    assert out["results"][0]["why"]


def test_exact_code_ocr_search(indexed):
    store, settings, indexer, engine, folder, samples = indexed
    if not OCREngine().available:
        pytest.skip("OCR unavailable")
    out = engine.search("ERR-404", mode="keyword")
    assert out["results"][0]["name"] == "login-error-screenshot.png"
    assert any("OCR" in w or "Exact" in w for w in out["results"][0]["why"])


def test_filters_and_sorting(indexed):
    *_, engine, folder, samples = indexed
    out = engine.search("budget", mode="keyword", category="spreadsheet")
    assert out["results"] and all(r["category"] == "spreadsheet" for r in out["results"])
    out2 = engine.search("budget", mode="keyword", sort="largest")
    sizes = [r["size"] for r in out2["results"]]
    assert sizes == sorted(sizes, reverse=True)


def test_relevance_score_not_probability(indexed):
    *_, engine, folder, samples = indexed
    out = engine.search("budget", mode="keyword")
    assert "not a probability" in out["score_note"]


def test_semantic_search_if_model_available(tmp_path, samples):
    settings = Settings()
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    embedder = EmbeddingEngine(cache_dir=os.path.join(root, "data", "model-cache"))
    if not embedder.available:
        pytest.skip(f"embedding model unavailable: {embedder.status()['error']}")
    store = Store(str(tmp_path / "i.db"))
    folder = store.add_folder(str(samples))
    indexer = Indexer(store, settings, OCREngine(), embedder)
    indexer.start(folder["id"]); indexer.wait(300)
    engine = SearchEngine(store, settings, embedder)
    out = engine.search("تكلفة السفر والإقامة", mode="semantic")
    names = [r["name"] for r in out["results"][:5]]
    assert any("ميزانية" in n or n == "trip-budget.xlsx" for n in names)
    assert out["semantic_available"] is True
    store.close()
