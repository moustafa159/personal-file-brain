"""Search-quality evaluation: Recall@K, MRR, latency. Same queries and
relevance judgments for keyword-only, semantic-only and hybrid modes."""
import statistics
import time


def evaluate(engine, queries, modes=("keyword", "semantic", "hybrid")):
    """queries: [{query, relevant: [filename,...], type}]"""
    report = {"n_queries": len(queries), "modes": {}}
    for mode in modes:
        recalls = {1: [], 5: [], 10: []}
        rrs, latencies, per_query = [], [], []
        for q in queries:
            t0 = time.perf_counter()
            out = engine.search(q["query"], mode=mode, limit=10)
            latencies.append((time.perf_counter() - t0) * 1000)
            names = [r["name"] for r in out["results"]]
            relevant = set(q["relevant"])
            if not relevant:
                # No-answer probe: recorded, excluded from recall/MRR means.
                per_query.append({"query": q["query"], "type": q.get("type"),
                                  "relevant": [], "top": names[:5], "rr": None,
                                  "semantic_available": out["semantic_available"]})
                continue
            for k in recalls:
                hit = len(relevant & set(names[:k]))
                recalls[k].append(hit / max(len(relevant), 1))
            rr = 0.0
            for i, name in enumerate(names, start=1):
                if name in relevant:
                    rr = 1.0 / i
                    break
            rrs.append(rr)
            per_query.append({"query": q["query"], "type": q.get("type"),
                              "relevant": q["relevant"], "top": names[:5],
                              "rr": round(rr, 3),
                              "semantic_available": out["semantic_available"]})
        lat_sorted = sorted(latencies)
        p95 = lat_sorted[min(len(lat_sorted) - 1, int(0.95 * len(lat_sorted)))] if lat_sorted else 0
        report["modes"][mode] = {
            "recall@1": round(statistics.mean(recalls[1]), 4) if recalls[1] else None,
            "recall@5": round(statistics.mean(recalls[5]), 4) if recalls[5] else None,
            "recall@10": round(statistics.mean(recalls[10]), 4) if recalls[10] else None,
            "mrr": round(statistics.mean(rrs), 4) if rrs else None,
            "median_latency_ms": round(statistics.median(latencies), 1) if latencies else None,
            "p95_latency_ms": round(p95, 1),
            "per_query": per_query,
        }
    return report
