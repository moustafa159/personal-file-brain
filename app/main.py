"""Personal File Brain web app. Localhost only (127.0.0.1:5004)."""
import io
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "examples"))

from flask import Flask, jsonify, request, send_file, send_from_directory

from pfb.config import Settings
from pfb.embeddings import EmbeddingEngine
from pfb.indexer import Indexer
from pfb.ocr import OCREngine
from pfb.search import SearchEngine
from pfb.security import is_sensitive, is_within
from pfb.store import Store

DATA_DIR = os.environ.get("PFB_DATA_DIR", os.path.join(ROOT, "data"))
os.makedirs(DATA_DIR, exist_ok=True)
settings = Settings.load(os.path.join(ROOT, "configs", "settings.yaml"))
store = Store(os.path.join(DATA_DIR, "index.db"))
saved = store.get_setting("settings")
if saved:
    settings.update(saved)
ocr = OCREngine(enabled=settings.ocr_enabled)
embedder = EmbeddingEngine(settings.embedding_model,
                           cache_dir=os.path.join(DATA_DIR, "model-cache"),
                           enabled=settings.semantic_enabled)
indexer = Indexer(store, settings, ocr, embedder)
engine = SearchEngine(store, settings, embedder)

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024


def err(message_ar, message_en, code=400):
    return jsonify({"error": message_ar, "error_en": message_en}), code


@app.get("/")
def index():
    return send_from_directory(os.path.join(ROOT, "app", "frontend"), "index.html")


@app.get("/api/health")
def health():
    return jsonify({"status": "ok", "app": "Personal File Brain",
                    "bind": "127.0.0.1", "port": 5004})


@app.get("/api/status")
def status():
    return jsonify({
        "semantic": embedder.status(),
        "ocr": ocr.status(),
        "visual_search": {"enabled": settings.visual_search_enabled,
                          "available": False,
                          "note": "Optional CLIP visual search is not installed; "
                                  "image search uses OCR text + metadata."},
        "settings": settings.to_dict(),
        "data_dir": DATA_DIR,
        "privacy": "Local only. No files leave this device.",
    })


@app.get("/api/dashboard")
def dashboard():
    return jsonify(store.dashboard())


@app.get("/api/folders")
def folders():
    return jsonify({"folders": store.list_folders()})


@app.post("/api/folders")
def add_folder():
    data = request.get_json(silent=True) or {}
    path = (data.get("path") or "").strip().strip('"')
    if not path:
        return err("اكتب مسار الفولدر الأول", "Folder path is required")
    path = os.path.abspath(os.path.expanduser(path))
    if not os.path.isdir(path):
        return err("الفولدر ده مش موجود على الجهاز", f"Folder not found: {path}", 404)
    if is_sensitive(path) and not data.get("override"):
        return err("الفولدر ده حساس ومستبعد افتراضيًا لحماية خصوصيتك",
                   "Sensitive folder excluded by default", 403)
    folder = store.add_folder(path)
    return jsonify({"folder": folder})


@app.delete("/api/folders/<int:folder_id>")
def remove_folder(folder_id):
    if not store.get_folder(folder_id):
        return err("الفولدر مش موجود في الفهرس", "Folder not indexed", 404)
    store.remove_folder(folder_id)
    return jsonify({"removed": folder_id,
                    "note": "Index entries removed; original files untouched."})


@app.post("/api/index/start")
def index_start():
    data = request.get_json(silent=True) or {}
    folder_id = data.get("folder_id")
    if folder_id is not None and not store.get_folder(folder_id):
        return err("الفولدر مش موجود في الفهرس", "Folder not indexed", 404)
    if not store.list_folders():
        return err("ضيف فولدر الأول عشان نبدأ الفهرسة", "Add a folder first")
    started = indexer.start(folder_id)
    return jsonify({"started": started, "progress": indexer.progress})


@app.post("/api/index/pause")
def index_pause():
    return jsonify({"paused": indexer.pause(), "progress": indexer.progress})


@app.post("/api/index/resume")
def index_resume():
    return jsonify({"resumed": indexer.resume(), "progress": indexer.progress})


@app.post("/api/index/cancel")
def index_cancel():
    return jsonify({"cancelled": indexer.cancel(), "progress": indexer.progress})


@app.get("/api/index/progress")
def index_progress():
    return jsonify(indexer.progress)


@app.get("/api/search")
def search():
    q = request.args.get("q", "")
    if not q.strip():
        return err("اكتب كلمة البحث الأول", "Query is required")
    mode = request.args.get("mode", "hybrid")
    if mode not in ("hybrid", "keyword", "semantic"):
        return err("وضع بحث غير معروف", "Unknown search mode")
    folder_id = request.args.get("folder_id", type=int)
    out = engine.search(
        q, mode=mode, category=request.args.get("category", "all"),
        folder_id=folder_id, sort=request.args.get("sort", "relevance"),
        limit=min(request.args.get("limit", 30, type=int), 100))
    if settings.history_enabled:
        store.add_history(q, out["total"])
    return jsonify(out)


@app.get("/api/duplicates")
def duplicates():
    return jsonify({"groups": store.duplicates(),
                    "note": "Duplicates are never deleted automatically."})


@app.get("/api/thumbnail/<int:file_id>")
def thumbnail(file_id):
    f = store.get_file(file_id)
    if not f or f["category"] != "image" or f["status"] != "indexed":
        return err("الصورة مش موجودة في الفهرس", "Image not indexed", 404)
    roots = [x["path"] for x in store.list_folders()]
    if not is_within(f["path"], roots) or not os.path.isfile(f["path"]):
        return err("المسار غير مصرح به", "Path not authorized", 403)
    try:
        from PIL import Image
        with Image.open(f["path"]) as img:
            img = img.convert("RGB")
            img.thumbnail((320, 320))
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=80)
            buf.seek(0)
        return send_file(buf, mimetype="image/jpeg")
    except Exception as e:
        return err("تعذر إنشاء الصورة المصغرة", str(e)[:200], 500)


@app.post("/api/open")
def open_result():
    data = request.get_json(silent=True) or {}
    file_id = data.get("file_id")
    action = data.get("action", "file")
    if action not in ("file", "folder"):
        return err("إجراء غير معروف", "Unknown action")
    f = store.get_file(file_id) if isinstance(file_id, int) else None
    if not f or f["status"] != "indexed":
        return err("الملف مش موجود في الفهرس", "File not indexed", 404)
    roots = [x["path"] for x in store.list_folders()]
    if not is_within(f["path"], roots):
        return err("المسار خارج الفولدرات المصرح بها", "Path outside authorized folders", 403)
    target = f["path"] if action == "file" else os.path.dirname(f["path"])
    if not os.path.exists(target):
        return err("الملف مش موجود على القرص", "File missing on disk", 404)
    # No shell, no user-controlled command: only the OS default opener on a
    # validated, indexed path.
    try:
        if sys.platform.startswith("win"):
            os.startfile(target)  # noqa: S606 - validated indexed path
        elif sys.platform == "darwin":
            subprocess.Popen(["open", target])
        else:
            subprocess.Popen(["xdg-open", target])
    except Exception as e:
        return err("تعذر فتح الملف", str(e)[:200], 500)
    return jsonify({"opened": target, "action": action})


@app.delete("/api/index")
def delete_index():
    if indexer.running:
        return err("استنى الفهرسة تخلص أو ألغيها الأول", "Indexing in progress", 409)
    store.delete_index()
    return jsonify({"deleted": True,
                    "note": "Index deleted. Original files were not touched."})


@app.get("/api/settings")
def get_settings():
    return jsonify(settings.to_dict())


@app.post("/api/settings")
def update_settings():
    data = request.get_json(silent=True) or {}
    settings.update(data)
    store.set_setting("settings", settings.to_dict())
    ocr.enabled = settings.ocr_enabled
    embedder.enabled = settings.semantic_enabled
    if not settings.semantic_enabled:
        embedder._model = None
        embedder._error = "semantic search disabled in settings"
    elif embedder._error and "disabled" in str(embedder._error):
        embedder._error = None
    return jsonify(settings.to_dict())


@app.get("/api/history")
def history():
    return jsonify({"history": store.list_history() if settings.history_enabled else []})


@app.delete("/api/history")
def clear_history():
    store.clear_history()
    return jsonify({"cleared": True})


@app.post("/api/sample/index")
def sample_index():
    """Create + index the labelled synthetic samples so users can try search."""
    import make_samples
    target = os.path.join(ROOT, "examples", "sample_files")
    if not os.path.isdir(target) or not os.listdir(target):
        make_samples.build(target)
    folder = store.add_folder(os.path.abspath(target))
    started = indexer.start(folder["id"])
    return jsonify({"folder": folder, "started": started,
                    "note": "Synthetic demo files only."})


@app.errorhandler(404)
def not_found(e):
    return err("الصفحة أو الخدمة مش موجودة", "Not found", 404)


@app.errorhandler(413)
def too_large(e):
    return err("الطلب أكبر من المسموح", "Request too large", 413)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5004, debug=False)
