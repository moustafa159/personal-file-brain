"""Incremental, read-only folder indexing with pause/resume/cancel."""
import hashlib
import os
import threading
import time

from . import extractors
from .normalize import normalize
from .security import is_sensitive


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def chunk_sections(sections, settings):
    """Split sections into overlapping chunks, preserving refs."""
    chunks = []
    for s in sections:
        text = s["text"].strip()
        if not text:
            continue
        size, overlap = settings.chunk_chars, settings.chunk_overlap
        if len(text) <= size:
            chunks.append({"ref": s["ref"], "kind": s["kind"], "text": text})
            continue
        start = 0
        part = 1
        while start < len(text):
            end = min(start + size, len(text))
            # Prefer a paragraph/space boundary near the end.
            if end < len(text):
                cut = max(text.rfind("\n", start, end), text.rfind(" ", start, end))
                if cut > start + size // 2:
                    end = cut
            piece = text[start:end].strip()
            if piece:
                chunks.append({"ref": f"{s['ref']} (part {part})",
                               "kind": s["kind"], "text": piece})
                part += 1
            if end >= len(text):
                break
            start = max(end - overlap, start + 1)
    return chunks


class Indexer:
    def __init__(self, store, settings, ocr, embedder):
        self.store = store
        self.settings = settings
        self.ocr = ocr
        self.embedder = embedder
        self._thread = None
        self._pause = threading.Event()
        self._cancel = threading.Event()
        self.progress = self._fresh_progress()

    def _fresh_progress(self):
        return {"state": "idle", "folder_id": None, "scanned": 0, "indexed": 0,
                "skipped_unchanged": 0, "skipped_excluded": 0, "failed": 0,
                "duplicates": 0, "bytes_processed": 0, "current_file": None,
                "started_at": None, "finished_at": None, "errors": []}

    @property
    def running(self):
        return self._thread is not None and self._thread.is_alive()

    def start(self, folder_id=None):
        if self.running:
            return False
        self._pause.clear()
        self._cancel.clear()
        self.progress = self._fresh_progress()
        self.progress["state"] = "running"
        self.progress["started_at"] = time.time()
        self._thread = threading.Thread(target=self._run, args=(folder_id,),
                                        daemon=True)
        self._thread.start()
        return True

    def pause(self):
        if self.running:
            self._pause.set()
            self.progress["state"] = "paused"
            return True
        return False

    def resume(self):
        if self.running:
            self._pause.clear()
            self.progress["state"] = "running"
            return True
        return False

    def cancel(self):
        if self.running:
            self._cancel.set()
            self._pause.clear()
            return True
        return False

    def wait(self, timeout=None):
        if self._thread:
            self._thread.join(timeout)

    def _run(self, folder_id):
        try:
            folders = self.store.list_folders()
            if folder_id is not None:
                folders = [f for f in folders if f["id"] == folder_id]
            for folder in folders:
                if self._cancel.is_set():
                    break
                self.progress["folder_id"] = folder["id"]
                self.store.set_folder_status(folder["id"], "indexing")
                self._index_folder(folder)
                self.store.set_folder_status(
                    folder["id"],
                    "cancelled" if self._cancel.is_set() else "indexed")
            self.progress["state"] = "cancelled" if self._cancel.is_set() else "done"
        except Exception as e:  # top-level guard; per-file errors handled inside
            self.progress["state"] = "error"
            self.progress["errors"].append({"file": None, "error": str(e)[:300]})
        finally:
            self.progress["finished_at"] = time.time()
            self.progress["current_file"] = None
            seen_hashes = {}
            for d in self.store.duplicates():
                seen_hashes[d["sha256"]] = d["copies"]
            self.progress["duplicates"] = sum(c - 1 for c in seen_hashes.values())

    def _scan(self, root):
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            # Prune sensitive/hidden dirs in-place; never follow symlinked dirs.
            keep = []
            for d in dirnames:
                full = os.path.join(dirpath, d)
                if os.path.islink(full) or is_sensitive(full, self.settings.excluded_names):
                    self.progress["skipped_excluded"] += 1
                else:
                    keep.append(d)
            dirnames[:] = keep
            for name in filenames:
                yield os.path.join(dirpath, name)

    def _index_folder(self, folder):
        root = folder["path"]
        seen = set()
        for path in self._scan(root):
            if self._cancel.is_set():
                return
            while self._pause.is_set() and not self._cancel.is_set():
                time.sleep(0.1)
            self.progress["scanned"] += 1
            self.progress["current_file"] = os.path.basename(path)
            ext = os.path.splitext(path)[1].lower()
            if ext not in extractors.SUPPORTED_EXTS:
                self.progress["skipped_excluded"] += 1
                continue
            if is_sensitive(path, self.settings.excluded_names):
                self.progress["skipped_excluded"] += 1
                continue
            try:
                st = os.stat(path)
            except OSError as e:
                self._fail(folder, path, ext, str(e))
                continue
            seen.add(path)
            if st.st_size > self.settings.max_file_size_mb * 1024 * 1024:
                self._fail(folder, path, ext,
                           f"file larger than {self.settings.max_file_size_mb} MB limit")
                continue
            existing = self.store.file_by_path(path)
            if (existing and existing["status"] == "indexed"
                    and existing["size"] == st.st_size
                    and abs((existing["mtime"] or 0) - st.st_mtime) < 1e-6):
                self.progress["skipped_unchanged"] += 1
                continue
            try:
                digest = sha256_of(path)
                if (existing and existing["status"] == "indexed"
                        and existing["sha256"] == digest):
                    self.progress["skipped_unchanged"] += 1
                    continue
                sections = extractors.extract(path, self.settings, self.ocr)
                chunks = chunk_sections(sections, self.settings)
                # Filename/metadata chunk so name-only searches also match.
                chunks.insert(0, {
                    "ref": "Filename", "kind": "metadata",
                    "text": f"{os.path.basename(path)} {os.path.basename(os.path.dirname(path))}"})
                for ch in chunks:
                    ch["normalized"] = normalize(ch["text"])
                    ch["embedding"] = None
                if self.settings.semantic_enabled:
                    vecs = self.embedder.embed([c["text"] for c in chunks])
                    if vecs is not None:
                        for ch, v in zip(chunks, vecs):
                            ch["embedding"] = v.tobytes()
                meta = {"path": path, "name": os.path.basename(path), "ext": ext,
                        "category": extractors.category_of(ext),
                        "mime": extractors.mime_of(path), "size": st.st_size,
                        "mtime": st.st_mtime, "ctime": st.st_ctime,
                        "sha256": digest, "status": "indexed", "error": None}
                self.store.upsert_file(folder["id"], meta, chunks)
                self.progress["indexed"] += 1
                self.progress["bytes_processed"] += st.st_size
            except Exception as e:
                self._fail(folder, path, ext, str(e), st)
        if not self._cancel.is_set():
            self.store.mark_missing(folder["id"], seen)

    def _fail(self, folder, path, ext, error, st=None):
        self.progress["failed"] += 1
        if len(self.progress["errors"]) < 100:
            self.progress["errors"].append(
                {"file": os.path.basename(path), "error": str(error)[:300]})
        try:
            meta = {"path": path, "name": os.path.basename(path), "ext": ext,
                    "category": extractors.category_of(ext),
                    "mime": extractors.mime_of(path),
                    "size": st.st_size if st else 0,
                    "mtime": st.st_mtime if st else None,
                    "ctime": st.st_ctime if st else None,
                    "sha256": None, "status": "failed", "error": str(error)[:300]}
            self.store.upsert_file(folder["id"], meta, [])
        except Exception:
            pass
