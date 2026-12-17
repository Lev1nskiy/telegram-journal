"""Frozen A/B Deep Search 2.0 benchmark (2.5.6.2 RC vs 2.5.7 RC).

Seeds 300 synthetic encrypted archive messages, indexes them with the real
checksummed local E5 ONNX encoder and evaluates 300 answerable + 40 no-answer
queries through the real HybridSearchProvider.  No external network is used
after the local model assets have been fetched.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]

CHILD = r"""
import json, math, os, sys, tempfile, time
from pathlib import Path
if os.name == "nt":
    from qa.local_qa_2511 import windows_import_compat
    windows_import_compat()
import search_model
from search_model import OnnxEncoder
from qa.search_fixture_250 import profile, message, drain
from search_contracts import parse_query
from search_providers import HybridSearchProvider

corpus_path, model_dir, output_path = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
corpus = json.loads(Path(corpus_path).read_text(encoding="utf-8"))
registry = json.loads(Path("search_models.json").read_text(encoding="utf-8"))
spec = registry["models"][registry["selected"]]
load_start = time.perf_counter()
encoder = OnnxEncoder(spec, model_dir)
encoder.load()
search_model._shared = encoder
model_load_seconds = time.perf_counter() - load_start
with tempfile.TemporaryDirectory() as folder:
    store, index = profile(Path(folder) / "search.sqlite3", encoder=encoder)
    base = int(time.time()) - 5000
    for message_id, row in enumerate(corpus["messages"], 1):
        message(store, message_id, row["text"], chat=22, now=base + message_id)
    index_start = time.perf_counter()
    drain(index)
    index_seconds = time.perf_counter() - index_start
    search_now = base + 4000
    provider = HybridSearchProvider(index)
    results = []
    for q in corpus["queries"]:
        started = time.perf_counter()
        query = parse_query(11, q["text"], now=search_now, mode="hybrid")
        hits = provider.search(query)
        elapsed = time.perf_counter() - started
        results.append({
            "id": q["id"], "text": q["text"], "gold": q["gold"], "category": q["category"],
            "answerable": q["answerable"], "hits": [int(h.source_id) for h in hits[:10]],
            "match_reasons": [h.match_reason for h in hits[:5]],
            "seconds": elapsed,
            "status": dict(provider.status) if isinstance(provider.status, dict) else {},
        })
    indexed = index.db.execute("SELECT count(*) FROM js_documents").fetchone()[0]
    failed = index.db.execute("SELECT count(*) FROM js_jobs WHERE state='FAILED'").fetchone()[0]
    store.db.close()
output = {
    "model_id": encoder.model_id, "model_load_seconds": round(model_load_seconds, 4),
    "index_seconds": round(index_seconds, 4), "indexed_documents": indexed,
    "failed_jobs": failed, "results": results,
}
output_path.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
"""


def percentile(values, q):
    if not values:
        return None
    values = sorted(values)
    return round(values[min(len(values) - 1, max(0, math.ceil(len(values) * q) - 1))], 6)


def run_child(root, corpus_path, model_dir):
    handler, name = tempfile.mkstemp(prefix="search257-", suffix=".json")
    os.close(handler)
    try:
        started = time.monotonic()
        result = subprocess.run(
            [sys.executable, "-c", CHILD, str(corpus_path), str(model_dir), name],
            cwd=str(root), capture_output=True, text=True, timeout=1200,
        )
        wall = round(time.monotonic() - started, 3)
        if result.returncode != 0:
            raise RuntimeError(
                f"Search benchmark failed in {root}: {result.stderr[-2000:]}\n{result.stdout[-800:]}"
            )
        value = json.loads(Path(name).read_text(encoding="utf-8"))
        value["process_wall_seconds"] = wall
        return value
    finally:
        try:
            Path(name).unlink()
        except OSError:
            pass


def summarize(child):
    results = child["results"]
    positive = [r for r in results if r["answerable"]]
    negative = [r for r in results if not r["answerable"]]
    hit_at_1 = hit_at_5 = 0
    precisions, recalls, ndcgs, rr = [], [], [], []
    latencies = []
    categories = {}
    for r in results:
        top5 = r["hits"][:5]
        gold = set(r["gold"])
        latencies.append(r["seconds"])
        if r["answerable"]:
            found = gold & set(top5)
            if found:
                hit_at_5 += 1
            if gold & set(r["hits"][:1]):
                hit_at_1 += 1
            precisions.append(len(found) / 5)
            recalls.append(len(found) / len(gold) if gold else 0)
            ideal = sum(1 / math.log2(i + 2) for i in range(min(5, len(gold))))
            dcg = sum((1 if doc in gold else 0) / math.log2(i + 2) for i, doc in enumerate(top5))
            ndcgs.append(dcg / ideal if ideal else 0)
            first = next((i for i, doc in enumerate(r["hits"], 1) if doc in gold), None)
            rr.append(1 / first if first else 0)
        cat = categories.setdefault(r["category"], {"queries": 0, "hits": 0, "top1": 0})
        cat["queries"] += 1
        if not r["answerable"]:
            continue
        cat["hits"] += int(bool(gold & set(top5)))
        cat["top1"] += int(bool(gold & set(r["hits"][:1])))
    npos = len(positive) or 1
    nneg = len(negative) or 1
    negative_hit = sum(bool(r["hits"]) for r in negative)
    summary = {
        "queries": len(results), "answerable_queries": len(positive),
        "negative_queries": len(negative),
        "recall_at_5": round(hit_at_5 / npos, 6),
        "hit_at_1": round(hit_at_1 / npos, 6),
        "precision_at_5": round(sum(precisions) / npos, 6),
        "mean_recall_at_5": round(sum(recalls) / npos, 6),
        "mrr": round(sum(rr) / npos, 6),
        "ndcg_at_5": round(sum(ndcgs) / npos, 6),
        "no_answer_false_positive_rate": round(negative_hit / nneg, 6),
        "correct_empty_rate": round((len(negative) - negative_hit) / nneg, 6),
        "negative_returned_nonempty": negative_hit,
        "latency_ms": {
            "p50": round((percentile(latencies, 0.50) or 0) * 1000, 3),
            "p95": round((percentile(latencies, 0.95) or 0) * 1000, 3),
            "p99": round((percentile(latencies, 0.99) or 0) * 1000, 3),
            "mean": round((sum(latencies) / max(1, len(latencies))) * 1000, 3),
        },
        "categories": {
            name: {
                "queries": value["queries"],
                "recall_at_5": round(value["hits"] / max(1, value["queries"]), 6),
                "hit_at_1": round(value["top1"] / max(1, value["queries"]), 6),
            }
            for name, value in sorted(categories.items())
        },
        "model_id": child["model_id"],
        "model_load_seconds": child["model_load_seconds"],
        "index_seconds": child["index_seconds"],
        "indexed_documents": child["indexed_documents"],
        "failed_jobs": child["failed_jobs"],
        "process_wall_seconds": child["process_wall_seconds"],
        "misses": [
            {"id": r["id"], "category": r["category"], "text": r["text"], "gold": r["gold"],
             "hits": r["hits"][:5]}
            for r in positive if not (set(r["gold"]) & set(r["hits"][:5]))
        ][:30],
        "negative_false_positives": [
            {"id": r["id"], "text": r["text"], "hits": r["hits"][:5],
             "reasons": r.get("match_reasons", [])[:5]}
            for r in negative if r["hits"]
        ][:25],
    }
    summary["quality_gate"] = "PASS" if (
        summary["recall_at_5"] >= 0.95 and child["failed_jobs"] == 0
        and child["indexed_documents"] == 300
    ) else "NO_GO"
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-root", type=Path, required=True)
    parser.add_argument("--candidate-root", type=Path, default=ROOT)
    parser.add_argument("--corpus", type=Path, default=ROOT / "qa" / "search_257" / "search_corpus.json")
    parser.add_argument("--model-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    corpus_path = args.corpus.resolve()
    expected = (corpus_path.parent / "search_corpus.sha256").read_text(encoding="utf-8").split()[0]
    actual = hashlib.sha256(corpus_path.read_bytes()).hexdigest()
    if actual != expected:
        raise SystemExit("Frozen search corpus SHA-256 mismatch")
    report = {
        "format": 1, "version": "2.5.7 RC", "baseline": "2.5.6.2 RC",
        "synthetic_only": True, "corpus_sha256": actual,
        "corpus_counts": json.loads(corpus_path.read_text(encoding="utf-8"))["counts"],
        "thresholds": {"recall_at_5_gte": 0.95},
        "baseline_result": None, "candidate_result": None, "result": "NO_GO",
    }
    baseline_child = run_child(args.baseline_root.resolve(), corpus_path, args.model_dir.resolve())
    candidate_child = run_child(args.candidate_root.resolve(), corpus_path, args.model_dir.resolve())
    baseline = summarize(baseline_child)
    candidate = summarize(candidate_child)
    report["baseline_result"] = baseline
    report["candidate_result"] = candidate
    report["delta"] = {
        key: round((candidate[key] or 0) - (baseline[key] or 0), 6)
        for key in ("recall_at_5", "hit_at_1", "precision_at_5", "mrr", "ndcg_at_5",
                    "correct_empty_rate", "no_answer_false_positive_rate")
    }
    report["result"] = "PASS" if candidate["quality_gate"] == "PASS" else "NO_GO"
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8", newline="\n")
    print(json.dumps({
        "result": report["result"],
        "baseline": {k: baseline[k] for k in ("recall_at_5", "precision_at_5", "mrr", "ndcg_at_5", "correct_empty_rate", "latency_ms")},
        "candidate": {k: candidate[k] for k in ("recall_at_5", "precision_at_5", "mrr", "ndcg_at_5", "correct_empty_rate", "latency_ms")},
        "delta": report["delta"], "candidate_gate": candidate["quality_gate"],
    }, ensure_ascii=False))
    return 0 if report["result"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
