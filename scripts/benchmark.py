"""Index the synthetic samples in a temp DB and evaluate search quality.
Usage: python scripts/benchmark.py [--keep-db PATH]
Writes artifacts/benchmark.json and prints a table. All numbers measured.
"""
import argparse
import json
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "examples"))

from pfb.config import Settings
from pfb.embeddings import EmbeddingEngine
from pfb.evaluation import evaluate
from pfb.indexer import Indexer
from pfb.ocr import OCREngine
from pfb.search import SearchEngine
from pfb.store import Store
import make_samples


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=None)
    ap.add_argument("--samples", default=os.path.join(ROOT, "examples", "sample_files"))
    args = ap.parse_args()
    if not os.listdir(args.samples):
        make_samples.build(args.samples)
    db = args.db or os.path.join(tempfile.mkdtemp(prefix="pfb-bench-"), "index.db")
    settings = Settings()
    store = Store(db)
    ocr = OCREngine(enabled=settings.ocr_enabled)
    embedder = EmbeddingEngine(settings.embedding_model,
                               cache_dir=os.path.join(ROOT, "data", "model-cache"),
                               enabled=settings.semantic_enabled)
    folder = store.add_folder(os.path.abspath(args.samples))
    indexer = Indexer(store, settings, ocr, embedder)
    t0 = time.perf_counter()
    indexer.start(folder["id"])
    indexer.wait()
    index_seconds = time.perf_counter() - t0
    progress = dict(indexer.progress)
    engine = SearchEngine(store, settings, embedder)
    report = evaluate(engine, make_samples.QUERIES)
    dash = store.dashboard()
    result = {
        "synthetic_samples": True,
        "sample_dir": os.path.abspath(args.samples),
        "indexing": {"seconds": round(index_seconds, 2),
                     "files_indexed": progress["indexed"],
                     "files_failed": progress["failed"],
                     "files_per_second": round(progress["indexed"] / index_seconds, 2)
                     if index_seconds else None,
                     "progress": {k: progress[k] for k in
                                  ("scanned", "indexed", "failed", "duplicates",
                                   "skipped_excluded", "bytes_processed")},
                     "errors": progress["errors"]},
        "dashboard": dash,
        "ocr_status": ocr.status(),
        "semantic_status": embedder.status(),
        "evaluation": report,
    }
    os.makedirs(os.path.join(ROOT, "artifacts"), exist_ok=True)
    with open(os.path.join(ROOT, "artifacts", "benchmark.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2, default=str)
    print(f"Indexed {progress['indexed']} files, failed {progress['failed']}, "
          f"in {index_seconds:.1f}s; index size {dash['index_size_bytes']} bytes")
    print("OCR:", ocr.status())
    print("Semantic available:", embedder.available)
    for mode, m in report["modes"].items():
        print(f"{mode:9s} R@1={m['recall@1']} R@5={m['recall@5']} R@10={m['recall@10']} "
              f"MRR={m['mrr']} median={m['median_latency_ms']}ms p95={m['p95_latency_ms']}ms")
    store.close()
    return result


if __name__ == "__main__":
    main()
