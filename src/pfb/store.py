"""SQLite store: metadata + FTS5 keyword index + embedding vectors.

Vectors are stored as float32 BLOBs in SQLite and compared with NumPy cosine
in memory. For a personal laptop corpus this avoids a native FAISS install on
Windows while keeping the same retrieval math; the interface allows swapping
in FAISS later. DB and vectors live in one transactional store, so they cannot
drift apart the way two separate index files can.
"""
import json
import os
import sqlite3
import threading
import time

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS folders(
  id INTEGER PRIMARY KEY, path TEXT UNIQUE NOT NULL, added_at REAL,
  last_indexed_at REAL, status TEXT DEFAULT 'pending');
CREATE TABLE IF NOT EXISTS files(
  id INTEGER PRIMARY KEY, folder_id INTEGER REFERENCES folders(id),
  path TEXT UNIQUE NOT NULL, name TEXT, ext TEXT, category TEXT, mime TEXT,
  size INTEGER, mtime REAL, ctime REAL, sha256 TEXT,
  status TEXT DEFAULT 'indexed', error TEXT, indexed_at REAL);
CREATE TABLE IF NOT EXISTS chunks(
  id INTEGER PRIMARY KEY, file_id INTEGER REFERENCES files(id) ON DELETE CASCADE,
  ref TEXT, kind TEXT, text TEXT, normalized TEXT, embedding BLOB);
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
  normalized, tokenize='unicode61');
CREATE TABLE IF NOT EXISTS history(
  id INTEGER PRIMARY KEY, query TEXT, ts REAL, results INTEGER);
CREATE INDEX IF NOT EXISTS idx_files_folder ON files(folder_id);
CREATE INDEX IF NOT EXISTS idx_files_sha ON files(sha256);
CREATE INDEX IF NOT EXISTS idx_chunks_file ON chunks(file_id);
"""


class Store:
    def __init__(self, db_path):
        self.db_path = db_path
        os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self._migrate()

    def _migrate(self):
        with self._lock:
            self.conn.executescript(SCHEMA)
            row = self.conn.execute(
                "SELECT value FROM meta WHERE key='schema_version'").fetchone()
            if row is None:
                self.conn.execute("INSERT INTO meta VALUES('schema_version',?)",
                                  (str(SCHEMA_VERSION),))
            # Future migrations would branch on the stored version here.
            self.conn.commit()

    def close(self):
        with self._lock:
            self.conn.close()

    # -- folders ---------------------------------------------------------
    def add_folder(self, path):
        with self._lock:
            cur = self.conn.execute(
                "INSERT OR IGNORE INTO folders(path, added_at) VALUES(?,?)",
                (path, time.time()))
            self.conn.commit()
            row = self.conn.execute("SELECT * FROM folders WHERE path=?", (path,)).fetchone()
            return dict(row)

    def list_folders(self):
        with self._lock:
            rows = self.conn.execute(
                """SELECT f.*, (SELECT COUNT(*) FROM files WHERE folder_id=f.id
                   AND status='indexed') AS file_count FROM folders f ORDER BY f.id"""
            ).fetchall()
            return [dict(r) for r in rows]

    def get_folder(self, folder_id):
        with self._lock:
            r = self.conn.execute("SELECT * FROM folders WHERE id=?", (folder_id,)).fetchone()
            return dict(r) if r else None

    def remove_folder(self, folder_id):
        """Remove folder + its index entries. Original files untouched."""
        with self._lock:
            file_ids = [r[0] for r in self.conn.execute(
                "SELECT id FROM files WHERE folder_id=?", (folder_id,))]
            for fid in file_ids:
                self._delete_file_chunks(fid)
            self.conn.execute("DELETE FROM files WHERE folder_id=?", (folder_id,))
            self.conn.execute("DELETE FROM folders WHERE id=?", (folder_id,))
            self.conn.commit()

    def set_folder_status(self, folder_id, status):
        with self._lock:
            self.conn.execute(
                "UPDATE folders SET status=?, last_indexed_at=? WHERE id=?",
                (status, time.time(), folder_id))
            self.conn.commit()

    # -- files/chunks ------------------------------------------------------
    def _delete_file_chunks(self, file_id):
        chunk_ids = [r[0] for r in self.conn.execute(
            "SELECT id FROM chunks WHERE file_id=?", (file_id,))]
        for cid in chunk_ids:
            self.conn.execute("DELETE FROM chunks_fts WHERE rowid=?", (cid,))
        self.conn.execute("DELETE FROM chunks WHERE file_id=?", (file_id,))

    def upsert_file(self, folder_id, meta, chunks):
        """chunks: [{ref, kind, text, normalized, embedding(bytes|None)}]"""
        with self._lock:
            row = self.conn.execute("SELECT id FROM files WHERE path=?",
                                    (meta["path"],)).fetchone()
            if row:
                fid = row[0]
                self._delete_file_chunks(fid)
                self.conn.execute(
                    """UPDATE files SET folder_id=?, name=?, ext=?, category=?,
                       mime=?, size=?, mtime=?, ctime=?, sha256=?, status=?,
                       error=?, indexed_at=? WHERE id=?""",
                    (folder_id, meta["name"], meta["ext"], meta["category"],
                     meta["mime"], meta["size"], meta["mtime"], meta["ctime"],
                     meta["sha256"], meta.get("status", "indexed"),
                     meta.get("error"), time.time(), fid))
            else:
                cur = self.conn.execute(
                    """INSERT INTO files(folder_id,path,name,ext,category,mime,
                       size,mtime,ctime,sha256,status,error,indexed_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (folder_id, meta["path"], meta["name"], meta["ext"],
                     meta["category"], meta["mime"], meta["size"], meta["mtime"],
                     meta["ctime"], meta["sha256"], meta.get("status", "indexed"),
                     meta.get("error"), time.time()))
                fid = cur.lastrowid
            for ch in chunks:
                cur = self.conn.execute(
                    "INSERT INTO chunks(file_id,ref,kind,text,normalized,embedding)"
                    " VALUES(?,?,?,?,?,?)",
                    (fid, ch["ref"], ch["kind"], ch["text"], ch["normalized"],
                     ch.get("embedding")))
                self.conn.execute("INSERT INTO chunks_fts(rowid, normalized) VALUES(?,?)",
                                  (cur.lastrowid, ch["normalized"]))
            self.conn.commit()
            return fid

    def mark_missing(self, folder_id, seen_paths):
        """Files in DB for this folder but not seen on disk -> unavailable."""
        with self._lock:
            rows = self.conn.execute(
                "SELECT id, path FROM files WHERE folder_id=? AND status='indexed'",
                (folder_id,)).fetchall()
            missing = [r for r in rows if r["path"] not in seen_paths]
            for r in missing:
                self._delete_file_chunks(r["id"])
                self.conn.execute(
                    "UPDATE files SET status='missing' WHERE id=?", (r["id"],))
            self.conn.commit()
            return len(missing)

    def get_file(self, file_id):
        with self._lock:
            r = self.conn.execute("SELECT * FROM files WHERE id=?", (file_id,)).fetchone()
            return dict(r) if r else None

    def file_by_path(self, path):
        with self._lock:
            r = self.conn.execute("SELECT * FROM files WHERE path=?", (path,)).fetchone()
            return dict(r) if r else None

    def all_chunks_with_files(self):
        with self._lock:
            rows = self.conn.execute(
                """SELECT c.id AS chunk_id, c.ref, c.kind, c.text, c.normalized,
                          c.embedding, f.id AS file_id, f.path, f.name, f.ext,
                          f.category, f.size, f.mtime, f.folder_id
                   FROM chunks c JOIN files f ON f.id=c.file_id
                   WHERE f.status='indexed'""").fetchall()
            return [dict(r) for r in rows]

    def fts_search(self, match_query, limit=100):
        with self._lock:
            rows = self.conn.execute(
                """SELECT rowid AS chunk_id, bm25(chunks_fts) AS score
                   FROM chunks_fts WHERE chunks_fts MATCH ? ORDER BY score LIMIT ?""",
                (match_query, limit)).fetchall()
            return [(r["chunk_id"], r["score"]) for r in rows]

    def duplicates(self):
        with self._lock:
            rows = self.conn.execute(
                """SELECT sha256, COUNT(*) AS copies, SUM(size) AS total_size,
                          MAX(size) AS one_size FROM files
                   WHERE status='indexed' AND sha256 IS NOT NULL
                   GROUP BY sha256 HAVING copies > 1 ORDER BY total_size DESC"""
            ).fetchall()
            out = []
            for r in rows:
                files = self.conn.execute(
                    "SELECT id, path, name, size, mtime FROM files WHERE sha256=?"
                    " AND status='indexed'", (r["sha256"],)).fetchall()
                out.append({
                    "sha256": r["sha256"], "copies": r["copies"],
                    "one_size": r["one_size"],
                    "wasted_bytes": r["total_size"] - r["one_size"],
                    "files": [dict(f) for f in files],
                })
            return out

    def dashboard(self):
        with self._lock:
            def one(sql, args=()):
                return self.conn.execute(sql, args).fetchone()[0]
            cats = {r["category"]: r["n"] for r in self.conn.execute(
                "SELECT category, COUNT(*) n FROM files WHERE status='indexed'"
                " GROUP BY category")}
            dups = self.duplicates()
            return {
                "total_files": one("SELECT COUNT(*) FROM files WHERE status='indexed'"),
                "total_chunks": one("SELECT COUNT(*) FROM chunks"),
                "by_category": cats,
                "documents": cats.get("document", 0),
                "images": cats.get("image", 0),
                "pdfs": cats.get("pdf", 0),
                "code_files": cats.get("code", 0),
                "failed_files": one("SELECT COUNT(*) FROM files WHERE status='failed'"),
                "missing_files": one("SELECT COUNT(*) FROM files WHERE status='missing'"),
                "duplicate_groups": len(dups),
                "duplicate_wasted_bytes": sum(d["wasted_bytes"] for d in dups),
                "folders": len(self.list_folders()),
                "index_size_bytes": sum(
                    os.path.getsize(self.db_path + suffix)
                    for suffix in ("", "-wal", "-shm")
                    if os.path.exists(self.db_path + suffix)),
                "last_indexed_at": one("SELECT MAX(indexed_at) FROM files"),
                "embedded_chunks": one(
                    "SELECT COUNT(*) FROM chunks WHERE embedding IS NOT NULL"),
            }

    def delete_index(self):
        """Delete all index data. Original files are never touched."""
        with self._lock:
            self.conn.executescript(
                "DELETE FROM chunks_fts; DELETE FROM chunks; DELETE FROM files;"
                "DELETE FROM folders; DELETE FROM history;")
            self.conn.commit()
            self.conn.execute("VACUUM")

    # -- history / settings -------------------------------------------------
    def add_history(self, query, results):
        with self._lock:
            self.conn.execute("INSERT INTO history(query, ts, results) VALUES(?,?,?)",
                              (query, time.time(), results))
            self.conn.execute(
                "DELETE FROM history WHERE id NOT IN"
                " (SELECT id FROM history ORDER BY id DESC LIMIT 50)")
            self.conn.commit()

    def list_history(self):
        with self._lock:
            return [dict(r) for r in self.conn.execute(
                "SELECT query, ts, results FROM history ORDER BY id DESC LIMIT 20")]

    def clear_history(self):
        with self._lock:
            self.conn.execute("DELETE FROM history")
            self.conn.commit()

    def get_setting(self, key, default=None):
        with self._lock:
            r = self.conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
            return json.loads(r[0]) if r else default

    def set_setting(self, key, value):
        with self._lock:
            self.conn.execute("INSERT OR REPLACE INTO meta VALUES(?,?)",
                              (key, json.dumps(value)))
            self.conn.commit()
