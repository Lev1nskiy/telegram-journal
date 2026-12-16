"""Evaluate baseline Reminders 2.5.5.2 on the independent corpus in a subprocess.

Run from the candidate repository with ``--source`` pointing to a detached
worktree at the baseline commit.  Baseline modules are imported before any
candidate modules; no production data or network access is used.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
import argparse
import hashlib
import json
import os
import re
import sys

META = None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    corpus = args.corpus.resolve()
    source = args.source.resolve()
    meta = json.loads((corpus / "manifest.json").read_text(encoding="utf-8"))
    base_stamp = int(meta["base_stamp"])
    zone = meta.get("timezone", "Europe/Moscow")
    if os.name == "nt":
        import msvcrt
        import types
        sys.modules.setdefault("resource", types.SimpleNamespace(
            RUSAGE_SELF=0, getrusage=lambda _: types.SimpleNamespace(ru_maxrss=0)))

        def flock(fd, flags):
            if hasattr(fd, "fileno"):
                fd = fd.fileno()
            previous = os.lseek(fd, 0, os.SEEK_CUR)
            os.lseek(fd, 0, os.SEEK_SET)
            try:
                msvcrt.locking(
                    fd,
                    msvcrt.LK_UNLCK if flags & 8 else msvcrt.LK_NBLCK if flags & 4 else msvcrt.LK_LOCK,
                    1,
                )
            finally:
                os.lseek(fd, previous, os.SEEK_SET)
        sys.modules.setdefault("fcntl", types.SimpleNamespace(
            LOCK_EX=2, LOCK_NB=4, LOCK_UN=8, flock=flock))
    # Baseline modules first: remove candidate repo from import precedence.
    candidate_root = str(Path(__file__).resolve().parents[1])
    sys.path[:] = [str(source)] + [p for p in sys.path if Path(p).resolve() != Path(candidate_root)]
    sys.path.insert(0, str(source))
    from journal_nlp import classify, temporal, normalize, action_text
    from memory_multitask import segments

    def load(name):
        return [json.loads(line) for line in (corpus / name).read_text(encoding="utf-8").splitlines() if line.strip()]

    def sha256(path):
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()

    splits = tuple(meta["splits"])
    casual_categories = {
        "casual_negative", "greeting_social_sarcasm", "question_info",
        "immediate_local", "past_report", "wish_hypothetical_quote",
    }

    def binary_metrics(tp, fp, fn, tn):
        precision = tp / max(1, tp + fp)
        recall = tp / max(1, tp + fn)
        f1 = 2 * precision * recall / max(1e-15, precision + recall)
        return {
            "tp": tp, "fp": fp, "fn": fn, "tn": tn,
            "precision": round(precision, 6), "recall": round(recall, 6),
            "f1": round(f1, 6),
            "false_positive_rate": round(fp / max(1, fp + tn), 6),
            "sample": tp + fp + fn + tn,
        }

    rows = load("labeled.jsonl")
    results = []
    for row in rows:
        decision = classify(row["text"], row["role"])
        pred_label = {"create": "task", "suggest": "defer", "ignore": "ignore"}.get(
            decision.decision, "other")
        results.append({
            "row": row, "decision": decision,
            "pred_task": decision.decision == "create",
            "pred_label": pred_label,
        })

    def metrics(selected):
        tp = sum(r["row"]["expected_task"] and r["pred_task"] for r in selected)
        fp = sum((not r["row"]["expected_task"]) and r["pred_task"] for r in selected)
        fn = sum(r["row"]["expected_task"] and not r["pred_task"] for r in selected)
        tn = len(selected) - tp - fp - fn
        value = binary_metrics(tp, fp, fn, tn)
        deferred = [r for r in selected if r["row"]["category"] == "deferred_task"]
        value["deferred_sample"] = len(deferred)
        value["deferred_recall"] = round(
            sum(r["pred_task"] for r in deferred) / max(1, len(deferred)), 6)
        casual = [r for r in selected if r["row"]["category"] in casual_categories]
        casual_fp = sum(r["pred_task"] for r in casual)
        value["casual_sample"] = len(casual)
        value["casual_fp_count"] = casual_fp
        value["casual_fp_rate"] = round(casual_fp / max(1, len(casual)), 6)
        value["decision_accuracy"] = round(
            sum(r["pred_label"] == r["row"]["expected_label"] for r in selected) / max(1, len(selected)), 6)
        return value

    per_split = {s: metrics([r for r in results if r["row"]["split"] == s]) for s in splits}
    full = metrics(results)
    categories = {}
    for category in sorted({r["row"]["category"] for r in results}):
        selected = [r for r in results if r["row"]["category"] == category]
        tp = sum(r["row"]["expected_task"] and r["pred_task"] for r in selected)
        fp = sum((not r["row"]["expected_task"]) and r["pred_task"] for r in selected)
        fn = sum(r["row"]["expected_task"] and not r["pred_task"] for r in selected)
        tn = len(selected) - tp - fp - fn
        categories[category] = binary_metrics(tp, fp, fn, tn)
    # executor mapping follows legacy assignee field
    legacy_to_executor = {
        "owner": "OWNER", "peer": "COUNTERPART", "counterpart": "COUNTERPART",
        "joint": "JOINT", "third_party": "THIRD_PARTY", "unknown": "UNKNOWN",
    }
    exec_rows = [r for r in results if r["row"].get("expected_executor")]
    exec_correct = sum(
        legacy_to_executor.get(r["decision"].assignee, "UNKNOWN") == r["row"]["expected_executor"]
        for r in exec_rows)
    per_executor = {}
    for bucket_name in sorted({r["row"]["expected_executor"] for r in exec_rows}):
        selected = [r for r in exec_rows if r["row"]["expected_executor"] == bucket_name]
        correct = sum(
            legacy_to_executor.get(r["decision"].assignee, "UNKNOWN") == bucket_name
            for r in selected)
        per_executor[bucket_name] = {
            "n": len(selected), "correct": correct,
            "accuracy": round(correct / len(selected), 6),
        }
    executor = {
        "rows": len(exec_rows), "correct": exec_correct,
        "accuracy": round(exec_correct / max(1, len(exec_rows)), 6),
        "per_class": per_executor, "threshold": 0.97,
    }
    temp_rows = [r for r in results if r["row"].get("expected_temporal")]
    temp_correct = 0
    temp_failures = []
    for r in temp_rows:
        row = r["row"]
        expected = row["expected_temporal"]
        actual = temporal(row["text"], base_stamp, zone)
        ok = (actual.precision == expected["precision"] and actual.due == expected["due"]
              and actual.end == expected["end"])
        temp_correct += ok
        if not ok and len(temp_failures) < 40:
            temp_failures.append({
                "id": row["id"], "split": row["split"], "text": row["text"],
                "expected": expected,
                "actual": {"precision": actual.precision, "due": actual.due,
                           "end": actual.end, "label": actual.label},
            })
    temporal_named = {
        "rows": len(temp_rows), "correct": temp_correct,
        "accuracy": round(temp_correct / max(1, len(temp_rows)), 6),
        "threshold": 0.97, "failures": temp_failures,
    }
    # standalone temporal suite
    temporal_suite_rows = load("temporal.jsonl")
    ts_correct = 0
    ts_failures = []
    for row in temporal_suite_rows:
        actual = temporal(row["text"], row["stamp"], row["zone"])
        ok = (actual.precision == row["expected_precision"]
              and actual.due == row["expected_due"]
              and actual.end == row["expected_end"])
        ts_correct += ok
        if not ok and len(ts_failures) < 40:
            ts_failures.append({"id": row["id"], "text": row["text"]})
    temporal_suite = {
        "rows": len(temporal_suite_rows), "correct": ts_correct,
        "accuracy": round(ts_correct / max(1, len(temporal_suite_rows)), 6),
        "threshold": 0.97, "passed": ts_correct / max(1, len(temporal_suite_rows)) >= 0.97,
        "failed": ts_failures,
    }
    # multitask baseline
    def norm_action(value):
        text = normalize(value or "")
        text = re.sub(r"[^а-яa-z0-9 ]+", " ", text)
        return " ".join(text.split())

    mt_rows = load("multitask.jsonl")
    tp = fp = fn = 0
    exact = 0
    for row in mt_rows:
        actual = []
        for seg in segments(row["text"]):
            decision = classify(seg.text, row["role"])
            if decision.decision in ("create", "suggest"):
                when = temporal(seg.text, base_stamp, zone)
                actual.append(norm_action(action_text(seg.text, when)))
        expected = [norm_action(v) for v in row["expected_actions"]]
        exp_set, act_set = set(expected), set(actual)
        tp += len(exp_set & act_set)
        fp += len(act_set - exp_set)
        fn += len(exp_set - act_set)
        if actual == expected:
            exact += 1
    precision = tp / max(1, tp + fp)
    recall = tp / max(1, tp + fn)
    f1 = 2 * precision * recall / max(1e-15, precision + recall)
    multitask = {
        "rows": len(mt_rows), "tp": tp, "fp": fp, "fn": fn,
        "precision": round(precision, 6), "recall": round(recall, 6),
        "f1": round(f1, 6), "exact_rows": exact,
        "threshold": 0.95, "passed": f1 >= 0.95,
    }
    report = {
        "format": 1,
        "release": "2.5.6 RC",
        "suite": "independent_natural_russian_256_baseline",
        "backend": "baseline-2.5.5.2@6bfc861935fdf96cf27e2ce03a4bb41660963674",
        "synthetic_only": True,
        "corpus_manifest_sha256": sha256(corpus / "manifest.json"),
        "corpus": meta,
        "suites": {
            "labeled": {
                "suite": "independent_labeled", "rows": len(rows), "full": full,
                "per_split": per_split, "held_out": per_split.get("held-out"),
                "categories": categories, "executor": executor,
                "temporal": temporal_named, "failed": [],
            },
            "temporal": temporal_suite,
            "multitask": multitask,
        },
        "failed_suites": [],
        "passed": False,  # baseline is a comparison point, not a release gate
    }
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "full_precision": full["precision"], "full_recall": full["recall"],
        "held_precision": per_split.get("held-out", {}).get("precision"),
        "deferred_recall": full["deferred_recall"],
        "casual_fp_rate": full["casual_fp_rate"],
        "executor": executor["accuracy"], "temporal_named": temporal_named["accuracy"],
        "temporal_suite": temporal_suite["accuracy"], "multitask_f1": multitask["f1"],
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
