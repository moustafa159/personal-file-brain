"""Hybrid retrieval: FTS5/BM25 + semantic embeddings + metadata, fused with
Reciprocal Rank Fusion (RRF). The displayed relevance score is a ranking
score only -- never a probability that the file is "the correct one".
"""
import os
import re
import time

from .normalize import normalize, tokenize, exact_tokens

# Small curated bilingual glossary for query expansion. Cross-lingual
# embeddings alone are weak on very short queries (e.g. an Arabic query for
# an English screenshot), so common file-search terms expand both ways.
# This is transparent and documented; it never changes stored content.
QUERY_EXPANSIONS = {
    "سكرين": ["screenshot"], "لقطة": ["screenshot"], "خطا": ["error", "failed"],
    "تسجيل": ["login"], "الدخول": ["login"], "كلمة": ["password"],
    "المرور": ["password"], "شهاده": ["certificate"], "ميزانيه": ["budget"],
    "رحله": ["trip", "travel"], "فندق": ["hotel"], "عقد": ["contract"],
    "دفع": ["payment"], "راتب": ["salary"], "تقرير": ["report"],
    "معماريه": ["architecture"], "بحث": ["search"], "ملف": ["file"],
    "صوره": ["image", "picture"], "جدول": ["table", "spreadsheet"],
    "مبيعات": ["sales"], "ايرادات": ["revenue"], "حجز": ["booking"],
    "تذكره": ["ticket"], "اجتماع": ["meeting"], "محاضره": ["lecture"],
    "screenshot": ["سكرين"], "error": ["خطا"], "login": ["تسجيل الدخول"],
    "password": ["كلمة المرور"], "certificate": ["شهاده"], "budget": ["ميزانيه"],
    "trip": ["رحله"], "hotel": ["فندق"], "contract": ["عقد"],
    "payment": ["دفع"], "report": ["تقرير"], "architecture": ["معماريه"],
    "sales": ["مبيعات"], "revenue": ["ايرادات"], "booking": ["حجز"],
    "ticket": ["تذكره"], "meeting": ["اجتماع"],
}


def expand_query(query):
    tokens = tokenize(query)
    extra = []
    for t in tokens:
        extra.extend(QUERY_EXPANSIONS.get(t, []))
    return tokens, extra


CATEGORY_FILTERS = {
    "all": None, "document": {"document"}, "pdf": {"pdf"}, "image": {"image"},
    "screenshot": {"image"}, "spreadsheet": {"spreadsheet"},
    "presentation": {"presentation"}, "code": {"code"}, "archive": {"archive"},
}


def _fts_query(tokens):
    safe = [t.replace('"', "") for t in tokens if t]
    if not safe:
        return None
    return " OR ".join(f'"{t}"' for t in safe)


def _snippet(text, query_tokens, width=220):
    if not text:
        return "", []
    low = normalize(text)
    pos = -1
    hits = []
    for tok in query_tokens:
        i = low.find(tok)
        if i >= 0:
            hits.append(tok)
            if pos < 0 or i < pos:
                pos = i
    if pos < 0:
        return text[:width].strip(), hits
    start = max(0, pos - width // 3)
    end = min(len(text), start + width)
    snip = text[start:end].strip()
    if start > 0:
        snip = "…" + snip
    if end < len(text):
        snip += "…"
    return snip, hits


class SearchEngine:
    def __init__(self, store, settings, embedder):
        self.store = store
        self.settings = settings
        self.embedder = embedder

    def search(self, query, mode="hybrid", category="all", folder_id=None,
               sort="relevance", limit=30, date_from=None, date_to=None):
        t0 = time.perf_counter()
        query = (query or "").strip()
        if not query:
            return {"query": query, "results": [], "mode": mode,
                    "semantic_available": False, "took_ms": 0}
        q_tokens, q_expanded = expand_query(query)
        q_all_tokens = q_tokens + [t for e in q_expanded for t in tokenize(e)]
        q_exact = exact_tokens(query)
        chunks = self.store.all_chunks_with_files()
        by_chunk = {c["chunk_id"]: c for c in chunks}

        allowed_cats = CATEGORY_FILTERS.get(category)
        def passes(c):
            if allowed_cats and c["category"] not in allowed_cats:
                return False
            if folder_id is not None and c["folder_id"] != folder_id:
                return False
            if date_from and (c["mtime"] or 0) < date_from:
                return False
            if date_to and (c["mtime"] or 0) > date_to:
                return False
            return True

        rankings = {}   # signal -> [chunk_id,...] best first
        signals = {}    # chunk_id -> set of explanation labels
        semantic_available = False

        if mode in ("hybrid", "keyword"):
            fq = _fts_query(q_all_tokens)
            if fq:
                try:
                    hits = self.store.fts_search(fq, limit=300)
                except Exception:
                    hits = []
                ranked = []
                for cid, _score in hits:
                    c = by_chunk.get(cid)
                    if c and passes(c):
                        ranked.append(cid)
                        label = "OCR text match" if c["kind"] == "ocr" else "Keyword match"
                        signals.setdefault(cid, set()).add(label)
                if ranked:
                    rankings["keyword"] = ranked

        if mode in ("hybrid", "semantic") and self.settings.semantic_enabled:
            semantic_query = query + (" " + " ".join(q_expanded) if q_expanded else "")
            vecs = self.embedder.embed([semantic_query])
            if vecs is not None:
                semantic_available = True
                import numpy as np
                q = vecs[0]
                scored = []
                for c in chunks:
                    if not c["embedding"] or not passes(c):
                        continue
                    v = np.frombuffer(c["embedding"], dtype="float32")
                    if v.shape[0] != q.shape[0]:
                        continue
                    scored.append((float(v @ q), c["chunk_id"]))
                scored.sort(reverse=True)
                ranked = [cid for sim, cid in scored[:300] if sim > 0.05]
                for cid in ranked:
                    c = by_chunk[cid]
                    label = ("OCR semantic match" if c["kind"] == "ocr"
                             else "Semantic similarity")
                    signals.setdefault(cid, set()).add(label)
                if ranked:
                    rankings["semantic"] = ranked

        if mode == "hybrid":
            # Metadata/filename signal.
            meta_ranked = []
            q_norm = normalize(query)
            seen_files = set()
            for c in chunks:
                if c["file_id"] in seen_files or not passes(c):
                    continue
                name_norm = normalize(c["name"])
                folder_norm = normalize(os.path.basename(os.path.dirname(c["path"])))
                score = 0
                if q_norm and q_norm in name_norm:
                    score += 3
                score += sum(1 for t in q_tokens if t in name_norm)
                score += sum(1 for t in q_tokens if t in folder_norm)
                if score:
                    meta_ranked.append((score, c["chunk_id"]))
                    seen_files.add(c["file_id"])
            meta_ranked.sort(reverse=True)
            ranked = [cid for _s, cid in meta_ranked]
            for cid in ranked:
                signals.setdefault(cid, set()).add("Filename/folder match")
            if ranked:
                rankings["metadata"] = ranked

        # Reciprocal Rank Fusion across signals.
        k = self.settings.rrf_k
        fused = {}
        for signal, ranked in rankings.items():
            weight = {"keyword": 1.0, "semantic": 1.0, "metadata": 0.7}[signal]
            for rank, cid in enumerate(ranked, start=1):
                fused[cid] = fused.get(cid, 0.0) + weight / (k + rank)

        # Exact phrase / code boost (original text, not normalized).
        q_lower = query.lower()
        for cid in list(fused):
            c = by_chunk[cid]
            if q_lower in c["text"].lower() or q_lower in c["name"].lower():
                fused[cid] *= 1.5
                signals.setdefault(cid, set()).add("Exact phrase match")
            elif any(t in c["text"].lower() for t in q_exact if any(ch.isdigit() for ch in t)):
                signals.setdefault(cid, set()).add("Exact code/number match")
            # Identifier-like tokens (build_itinerary, ERR-404) are strong
            # exact signals when they appear verbatim.
            ident = [t for t in q_exact if "_" in t or "-" in t]
            if ident and any(t in c["text"].lower() or t in c["name"].lower() for t in ident):
                fused[cid] *= 1.6
                signals.setdefault(cid, set()).add("Exact identifier match")

        # Collapse chunks to best chunk per file.
        best_per_file = {}
        for cid, score in fused.items():
            c = by_chunk[cid]
            cur = best_per_file.get(c["file_id"])
            if cur is None or score > cur[1]:
                best_per_file[c["file_id"]] = (cid, score)

        results = []
        for file_id, (cid, score) in best_per_file.items():
            c = by_chunk[cid]
            snippet, hits = _snippet(c["text"], q_tokens)
            results.append({
                "file_id": file_id,
                "name": c["name"],
                "path": c["path"],
                "folder": os.path.dirname(c["path"]),
                "ext": c["ext"],
                "category": c["category"],
                "size": c["size"],
                "mtime": c["mtime"],
                "ref": c["ref"],
                "kind": c["kind"],
                "snippet": snippet,
                "highlight_terms": hits,
                "relevance_score": round(score * 1000, 3),
                "why": sorted(signals.get(cid, set())),
            })

        if sort == "newest":
            results.sort(key=lambda r: r["mtime"] or 0, reverse=True)
        elif sort == "oldest":
            results.sort(key=lambda r: r["mtime"] or 0)
        elif sort == "largest":
            results.sort(key=lambda r: r["size"] or 0, reverse=True)
        else:
            results.sort(key=lambda r: r["relevance_score"], reverse=True)

        return {
            "query": query, "mode": mode,
            "semantic_available": semantic_available,
            "results": results[:limit],
            "total": len(results),
            "took_ms": round((time.perf_counter() - t0) * 1000, 1),
            "score_note": "Relevance score is a ranking score, not a probability.",
        }
