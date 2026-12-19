"""Frozen Deep Search 2.5.7.1 benchmark: quality, no-answer, latency, A/B/ablation.

Runs the real encrypted archive fixture + real checksummed local E5 ONNX encoder
through the product query parser/search provider.  No external network access
is used after the model assets have been installed.  All messages/queries are
synthetic and the corpus SHA-256 is verified against the frozen manifest.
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
import json, os, sys, tempfile, time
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
mode_arg = sys.argv[4] if len(sys.argv) > 4 else "hybrid"
gate_arg = sys.argv[5] if len(sys.argv) > 5 else "default"
mode = "hybrid" if mode_arg == "lexical" else mode_arg
corpus = json.loads(Path(corpus_path).read_text(encoding="utf-8"))
registry = json.loads(Path("search_models.json").read_text(encoding="utf-8"))
spec = dict(registry["models"][registry["selected"]])
if gate_arg == "on":
    spec["relevance_gate"] = True
elif gate_arg == "off":
    spec["relevance_gate"] = False
load_start = time.perf_counter()
encoder = OnnxEncoder(spec, model_dir)
# Keep encoder.spec consistent with the selected ablation without changing vectors.
encoder.spec = dict(encoder.spec)
if gate_arg == "on":
    encoder.spec["relevance_gate"] = True
elif gate_arg == "off":
    encoder.spec["relevance_gate"] = False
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
        query = parse_query(11, q["text"], now=search_now, mode=mode)
        if mode_arg == "lexical":
            query.search_mode = "lexical"
        hits = provider.search(query)
        elapsed = time.perf_counter() - started
        results.append({
            "id": q["id"], "text": q["text"], "gold": q["gold"], "category": q["category"],
            "answerable": q["answerable"], "negative_kind": q.get("negative_kind"),
            "hits": [int(h.source_id) for h in hits],
            "match_reasons": [h.match_reason for h in hits[:10]],
            "seconds": elapsed,
            "status": dict(provider.status) if isinstance(provider.status, dict) else {},
        })
    indexed = index.db.execute("SELECT count(*) FROM js_documents").fetchone()[0]
    failed = index.db.execute("SELECT count(*) FROM js_jobs WHERE state='FAILED'").fetchone()[0]
    store.db.close()
output = {
    "model_id": encoder.model_id, "model_load_seconds": round(model_load_seconds, 4),
    "index_seconds": round(index_seconds, 4), "indexed_documents": indexed,
    "failed_jobs": failed, "mode": mode, "gate": gate_arg, "results": results,
}
output_path.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
"""


def percentile(values, q):
    if not values:
        return None
    values = sorted(values)
    return round(values[min(len(values) - 1, max(0, math.ceil(len(values) * q) - 1))], 6)


def run_child(root, corpus_path, model_dir, *, mode="hybrid", gate="default", timeout=1800):
    handler, name = tempfile.mkstemp(prefix="search2571-", suffix=".json")
    os.close(handler)
    try:
        started = time.monotonic()
        result = subprocess.run(
            [sys.executable, "-c", CHILD, str(corpus_path), str(model_dir), name, mode, gate],
            cwd=str(root), capture_output=True, text=True, timeout=timeout,
        )
        wall = round(time.monotonic() - started, 3)
        if result.returncode != 0:
            raise RuntimeError(
                f"Search benchmark failed in {root} mode={mode} gate={gate}: "
                f"{result.stderr[-2500:]}\n{result.stdout[-800:]}"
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
    hit5 = 0
    false_empty = 0
    recalls = []
    precisions = []
    ndcgs = []
    rr = []
    latencies = []
    returned_total = 0
    returned_relevant = 0
    categories = {}
    for r in results:
        hits = r["hits"]
        top5 = hits[:5]
        gold = set(r["gold"])
        latencies.append(r["seconds"])
        if not hits and r["answerable"]:
            false_empty += 1
        if r["answerable"]:
            found = gold & set(top5)
            if found:
                hit5 += 1
            precisions.append(len(found) / 5.0)
            recalls.append(len(found) / len(gold) if gold else 0.0)
            ideal = sum(1.0 / math.log2(i + 2) for i in range(min(5, len(gold))))
            dcg = sum((1.0 if doc in gold else 0.0) / math.log2(i + 2)
                      for i, doc in enumerate(top5))
            ndcgs.append(dcg / ideal if ideal else 0.0)
            first = next((i for i, doc in enumerate(hits, 1) if doc in gold), None)
            rr.append(1.0 / first if first else 0.0)
            cat = categories.setdefault(r["category"], {
                "queries": 0, "hit5": 0, "recall": 0.0, "mrr": 0.0, "ndcg": 0.0,
                "returned": 0, "relevant": 0, "false_empty": 0,
            })
            cat["queries"] += 1
            cat["hit5"] += int(bool(found))
            cat["recall"] += len(found) / len(gold) if gold else 0.0
            cat["mrr"] += 1.0 / first if first else 0.0
            cat["ndcg"] += dcg / ideal if ideal else 0.0
            cat["false_empty"] += int(not hits)
        returned_total += len(hits)
        returned_relevant += len(set(hits) & gold)
        if r["answerable"]:
            cat = categories.setdefault(r["category"], {})
            # The category row was created above for every answerable result.
            cat["returned"] = cat.get("returned", 0) + len(hits)
            cat["relevant"] = cat.get("relevant", 0) + len(set(hits) & gold)
    npos = len(positive) or 1
    nneg = len(negative) or 1
    negative_hit = sum(bool(r["hits"]) for r in negative)
    returned_precision = returned_relevant / returned_total if returned_total else 0.0
    summary = {
        "queries": len(results),
        "answerable_queries": len(positive),
        "negative_queries": len(negative),
        "hit_rate_at_5": round(hit5 / npos, 6),
        "recall_at_5": round(sum(recalls) / npos, 6),
        "precision_at_5": round(sum(precisions) / npos, 6),
        "returned_result_precision": round(returned_precision, 6),
        "returned_results_total": returned_total,
        "returned_relevant_total": returned_relevant,
        "false_empty_rate": round(false_empty / npos, 6),
        "mrr": round(sum(rr) / npos, 6),
        "ndcg_at_5": round(sum(ndcgs) / npos, 6),
        "correct_empty_rate": round((len(negative) - negative_hit) / nneg, 6),
        "false_result_rate": round(negative_hit / nneg, 6),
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
                "hit_rate_at_5": round(value["hit5"] / max(1, value["queries"]), 6),
                "recall_at_5": round(value["recall"] / max(1, value["queries"]), 6),
                "mrr": round(value["mrr"] / max(1, value["queries"]), 6),
                "ndcg_at_5": round(value["ndcg"] / max(1, value["queries"]), 6),
                "returned_result_precision": round(
                    value.get("relevant", 0) / max(1, value.get("returned", 0)), 6),
                "false_empty_rate": round(value["false_empty"] / max(1, value["queries"]), 6),
            }
            for name, value in sorted(categories.items()) if value.get("queries")
        },
        "model_id": child["model_id"],
        "model_load_seconds": child["model_load_seconds"],
        "index_seconds": child["index_seconds"],
        "indexed_documents": child["indexed_documents"],
        "failed_jobs": child["failed_jobs"],
        "process_wall_seconds": child["process_wall_seconds"],
        "mode": child.get("mode"), "gate": child.get("gate"),
        "misses": [
            {"id": r["id"], "category": r["category"], "text": r["text"], "gold": r["gold"],
             "hits": r["hits"][:5]}
            for r in positive if not (set(r["gold"]) & set(r["hits"][:5]))
        ][:30],
        "false_empty_examples": [
            {"id": r["id"], "category": r["category"], "text": r["text"], "gold": r["gold"]}
            for r in positive if not r["hits"]
        ][:15],
        "negative_false_positives": [
            {"id": r["id"], "negative_kind": r.get("negative_kind"), "text": r["text"],
             "hits": r["hits"][:5], "reasons": r.get("match_reasons", [])[:5]}
            for r in negative if r["hits"]
        ][:30],
    }
    summary["paraphrase_hit_rate_at_5"] = summary["categories"].get(
        "paraphrase", {}).get("hit_rate_at_5", 0.0)
    expected_documents = child.get("expected_documents", child["indexed_documents"])
    summary["quality_gate"] = "PASS" if (
        summary["hit_rate_at_5"] >= 0.95
        and summary["returned_result_precision"] >= 0.90
        and summary["false_empty_rate"] <= 0.05
        and summary["mrr"] >= 0.95
        and summary["ndcg_at_5"] >= 0.95
        and summary["correct_empty_rate"] >= 0.95
        and summary["false_result_rate"] <= 0.05
        and summary["paraphrase_hit_rate_at_5"] >= 0.95
        and child["failed_jobs"] == 0
        and child["indexed_documents"] == expected_documents
    ) else "NO_GO"
    return summary


def verify_frozen(corpus_path):
    manifest = corpus_path.parent / "manifest.json"
    expected = None
    if manifest.is_file():
        data = json.loads(manifest.read_text(encoding="utf-8"))
        for value in data.get("splits", {}).values():
            if value.get("file") == corpus_path.name:
                expected = value.get("sha256")
                break
    if not expected:
        sidecar = corpus_path.with_suffix(".sha256")
        if sidecar.is_file():
            expected = sidecar.read_text(encoding="utf-8").split()[0]
    if not expected:
        raise SystemExit(f"Frozen corpus SHA-256 is missing for {corpus_path}")
    actual = hashlib.sha256(corpus_path.read_bytes()).hexdigest()
    if actual != expected:
        raise SystemExit(f"Frozen corpus SHA-256 mismatch: {actual} != {expected}")
    return actual


def run_variant(root, corpus_path, model_dir, *, mode, gate, corpus_sha, counts, timeout):
    child = run_child(root, corpus_path, model_dir, mode=mode, gate=gate, timeout=timeout)
    child["expected_documents"] = counts.get("messages", child["indexed_documents"])
    summary = summarize(child)
    summary["corpus_sha256"] = corpus_sha
    summary["corpus_counts"] = counts
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-root", type=Path)
    parser.add_argument("--previous-root", type=Path)
    parser.add_argument("--candidate-root", type=Path, default=ROOT)
    parser.add_argument("--corpus", type=Path,
                        default=ROOT / "qa" / "search_2571" / "holdout.json")
    parser.add_argument("--model-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--variant", choices=("candidate", "ablation", "ab", "all"),
                        default="candidate",
                        help="candidate only, ablations, A/B/C, or all variants")
    parser.add_argument("--timeout", type=int, default=1800)
    args = parser.parse_args(argv)
    corpus_path = args.corpus.resolve()
    corpus_sha = verify_frozen(corpus_path)
    corpus = json.loads(corpus_path.read_text(encoding="utf-8"))
    counts = corpus.get("counts", {})
    model_dir = args.model_dir.resolve()
    candidate_version=(args.candidate_root/"VERSION").read_text(encoding="utf-8").strip()
    candidate_label=candidate_version.removesuffix(" RC")
    if candidate_label in ("2.5.6.2","2.5.7") or not candidate_label:
        raise ValueError("Кандидат должен отличаться от контрольных версий")
    report = {
        "format": 1, "version": candidate_version, "synthetic_only": True,
        "corpus": str(corpus_path.name), "corpus_sha256": corpus_sha,
        "corpus_counts": counts, "variants": {}, "result": "NO_GO",
        "thresholds": {
            "correct_empty_rate_gte": 0.95, "false_result_rate_lte": 0.05,
            "hit_rate_at_5_gte": 0.95, "false_empty_rate_lte": 0.05,
            "returned_result_precision_gte": 0.90, "mrr_gte": 0.95,
            "ndcg_at_5_gte": 0.95, "paraphrase_hit_rate_at_5_gte": 0.95,
            "recall_drop_vs_baseline_lte": 0.02,
        },
    }
    if args.variant in ("ab", "all") and args.baseline_root:
        report["variants"]["2.5.6.2"] = run_variant(
            args.baseline_root.resolve(), corpus_path, model_dir, mode="hybrid",
            gate="off", corpus_sha=corpus_sha, counts=counts, timeout=args.timeout)
    if args.variant in ("ab", "all") and args.previous_root:
        report["variants"]["2.5.7"] = run_variant(
            args.previous_root.resolve(), corpus_path, model_dir, mode="hybrid",
            gate="off", corpus_sha=corpus_sha, counts=counts, timeout=args.timeout)
    if args.variant in ("candidate", "ab", "all", "ablation"):
        candidate = run_variant(
            args.candidate_root.resolve(), corpus_path, model_dir, mode="hybrid",
            gate="on", corpus_sha=corpus_sha, counts=counts, timeout=args.timeout)
        report["variants"][candidate_label] = candidate
    if args.variant in ("ablation", "all"):
        for label, mode, gate in (
            ("lexical_only", "lexical", "off"),
            ("semantic_only", "semantic", "off"),
            ("hybrid_no_gate", "hybrid", "off"),
        ):
            report["variants"][label] = run_variant(
                args.candidate_root.resolve(), corpus_path, model_dir, mode=mode,
                gate=gate, corpus_sha=corpus_sha, counts=counts, timeout=args.timeout)
    # Determine quality gate. For A/B, require candidate PASS and recall drop <=2pp.
    candidate_summary = report["variants"].get(candidate_label)
    if candidate_summary is None:
        report["result"] = "NO_GO"
    else:
        ok = candidate_summary["quality_gate"] == "PASS"
        if "2.5.6.2" in report["variants"]:
            baseline = report["variants"]["2.5.6.2"]
            ok = ok and (baseline["recall_at_5"] - candidate_summary["recall_at_5"]) <= 0.02
        report["result"] = "PASS" if ok else "NO_GO"
        report["candidate_result"] = candidate_summary
        if "2.5.6.2" in report["variants"]:
            report["baseline_result"] = report["variants"]["2.5.6.2"]
        if "2.5.7" in report["variants"]:
            report["previous_result"] = report["variants"]["2.5.7"]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8", newline="\n")
    compact = {name: {key: value[key] for key in (
        "hit_rate_at_5", "recall_at_5", "precision_at_5", "returned_result_precision",
        "false_empty_rate", "mrr", "ndcg_at_5", "correct_empty_rate",
        "false_result_rate", "latency_ms", "quality_gate")}
        for name, value in report["variants"].items()}
    print(json.dumps({"result": report["result"], "variants": compact}, ensure_ascii=False))
    return 0 if report["result"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
