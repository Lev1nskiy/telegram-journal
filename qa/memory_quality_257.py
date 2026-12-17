"""A/B quality evaluation for Intelligent Memory 2.0 (2.5.7 RC).

Runs the real side-effect-free reminders_engine.decide() in isolated child
interpreters for baseline (2.5.6.2 RC) and candidate checkouts.  Labels are
synthetic authored examples; no user messages or external services are used.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
BASE_STAMP = 1812522600
ZONE = "Europe/Moscow"

CHILD = r"""
import json, sys
sys.path.insert(0, ".")
from reminders_engine import decide
BASE = 1812522600
ZONE = "Europe/Moscow"
rows = [json.loads(line) for line in open(sys.argv[1], encoding="utf-8") if line.strip()]
mandatory = json.load(open(sys.argv[2], encoding="utf-8"))
output_path = sys.argv[3]
results = []
for row in rows:
    decision = decide(row["text"], row["role"], BASE, ZONE, source_type="text")
    predicted = decision.decision in ("CREATE_TASK", "DEFER_DECISION")
    results.append({
        "id": row.get("id"), "category": row.get("category"), "hard": row.get("hard", ""),
        "role": row["role"], "text": row["text"], "expected": bool(row["expected_task"]),
        "predicted": bool(predicted), "decision": decision.decision,
        "reason": decision.reason_code, "executor": decision.executor,
        "action": decision.action, "temporal_precision": decision.temporal.precision,
        "temporal_due": decision.temporal.due,
    })
mandatory_results = []
for row in mandatory:
    decision = decide(row["text"], row["role"], BASE, ZONE, source_type="text")
    predicted = decision.decision in ("CREATE_TASK", "DEFER_DECISION")
    mandatory_results.append({
        "id": row.get("id"), "text": row["text"], "role": row["role"],
        "expected": bool(row["expected_task"]), "predicted": bool(predicted),
        "decision": decision.decision, "reason": decision.reason_code,
        "executor": decision.executor,
    })
with open(output_path, "w", encoding="utf-8", newline="\n") as stream:
    stream.write(json.dumps({"results": results, "mandatory": mandatory_results}, ensure_ascii=False) + "\n")
"""


def run_child(root, data_path, mandatory_path):
    import tempfile

    handler, name = tempfile.mkstemp(prefix="memory257-", suffix=".json")
    os.close(handler)
    try:
        result = subprocess.run(
            [sys.executable, "-c", CHILD, str(data_path), str(mandatory_path), name],
            cwd=str(root), capture_output=True, text=True, timeout=300,
        )
        if result.returncode != 0:
            raise RuntimeError(f"Child evaluation failed in {root}: {result.stderr[-1500:]}")
        return json.loads(Path(name).read_text(encoding="utf-8"))
    finally:
        try:
            Path(name).unlink()
        except OSError:
            pass


def ratio(n, d):
    return round(n / d, 6) if d else None


def summarize(payload, mandatory_expected=True):
    rows = payload["results"]
    tp = sum(r["expected"] and r["predicted"] for r in rows)
    fp = sum((not r["expected"]) and r["predicted"] for r in rows)
    fn = sum(r["expected"] and not r["predicted"] for r in rows)
    tn = len(rows) - tp - fp - fn
    precision = ratio(tp, tp + fp)
    recall = ratio(tp, tp + fn)
    f1 = (round(2 * precision * recall / (precision + recall), 6)
          if precision and recall and precision + recall else 0.0)
    fpr = ratio(fp, fp + tn)
    categories = {}
    for category in sorted({r["category"] for r in rows}):
        selected = [r for r in rows if r["category"] == category]
        ctp = sum(r["expected"] and r["predicted"] for r in selected)
        cfp = sum((not r["expected"]) and r["predicted"] for r in selected)
        cfn = sum(r["expected"] and not r["predicted"] for r in selected)
        ctn = len(selected) - ctp - cfp - cfn
        categories[category] = {
            "sample": len(selected), "tp": ctp, "fp": cfp, "fn": cfn, "tn": ctn,
            "precision": ratio(ctp, ctp + cfp), "recall": ratio(ctp, ctp + cfn),
            "false_positive_rate": ratio(cfp, cfp + ctn),
            "errors": [{"text": r["text"], "expected": r["expected"], "decision": r["decision"],
                        "reason": r["reason"]} for r in selected
                       if r["expected"] != r["predicted"]][:12],
        }
    hard_neg = [r for r in rows if r["expected"] is False and r.get("hard") == "hard_negative"]
    hard_pos = [r for r in rows if r["expected"] is True and r.get("hard") == "hard_positive"]
    mandatory_pass = sum(r["expected"] == r["predicted"] for r in payload["mandatory"])
    mandatory = {
        "total": len(payload["mandatory"]), "passed": mandatory_pass,
        "accuracy": ratio(mandatory_pass, len(payload["mandatory"])),
        "failed": [{"text": r["text"], "expected": r["expected"], "decision": r["decision"],
                    "reason": r["reason"]} for r in payload["mandatory"]
                   if r["expected"] != r["predicted"]],
    }
    result = {
        "rows": len(rows), "tp": tp, "fp": fp, "fn": fn, "tn": tn,
        "precision": precision, "recall": recall, "f1": f1, "false_positive_rate": fpr,
        "hard_negative_false_positive_rate": ratio(
            sum(r["predicted"] for r in hard_neg), len(hard_neg)) if hard_neg else None,
        "hard_positive_recall": ratio(
            sum(r["predicted"] for r in hard_pos), len(hard_pos)) if hard_pos else None,
        "mandatory": mandatory,
        "categories": categories,
    }
    result["quality_gate"] = "PASS" if (
        precision is not None and precision >= 0.98
        and recall is not None and recall >= 0.95
        and fpr is not None and fpr <= 0.01
        and mandatory["failed"] == []
    ) else "NO_GO"
    return result


def load_rows(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-root", type=Path, required=True)
    parser.add_argument("--candidate-root", type=Path, default=ROOT)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "qa" / "memory_257")
    parser.add_argument("--splits", default="dev")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    data_dir = args.data_dir.resolve()
    mandatory_path = data_dir / "mandatory_cases.json"
    if not mandatory_path.is_file():
        raise SystemExit("Missing mandatory_cases.json")
    report = {
        "format": 1, "version": "2.5.7 RC", "baseline": "2.5.6.2 RC",
        "synthetic_only": True, "base_stamp": BASE_STAMP, "zone": ZONE,
        "splits": {}, "thresholds": {
            "precision_gte": 0.98, "recall_gte": 0.95,
            "false_positive_rate_lte": 0.01, "mandatory_pass_required": True,
        },
    }
    all_pass = True
    for split in [value.strip() for value in args.splits.split(",") if value.strip()]:
        path = data_dir / f"{split}.jsonl"
        if not path.is_file():
            raise SystemExit(f"Missing split: {path}")
        rows = load_rows(path)
        baseline_payload = run_child(args.baseline_root.resolve(), path, mandatory_path)
        candidate_payload = run_child(args.candidate_root.resolve(), path, mandatory_path)
        baseline = summarize(baseline_payload)
        candidate = summarize(candidate_payload)
        report["splits"][split] = {
            "file": str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path),
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "rows": len(rows),
            "baseline": baseline, "candidate": candidate,
            "delta": {
                "precision": round((candidate["precision"] or 0) - (baseline["precision"] or 0), 6),
                "recall": round((candidate["recall"] or 0) - (baseline["recall"] or 0), 6),
                "false_positive_rate": round((candidate["false_positive_rate"] or 0) - (baseline["false_positive_rate"] or 0), 6),
                "f1": round((candidate["f1"] or 0) - (baseline["f1"] or 0), 6),
            },
        }
        if candidate["quality_gate"] != "PASS":
            all_pass = False
    report["mandatory_sha256"] = hashlib.sha256(mandatory_path.read_bytes()).hexdigest()
    report["result"] = "PASS" if all_pass else "NO_GO"
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8", newline="\n")
    summary = {
        "result": report["result"],
        "splits": {name: {
            "baseline": {k: value["baseline"][k] for k in ("precision", "recall", "f1", "false_positive_rate")},
            "candidate": {k: value["candidate"][k] for k in ("precision", "recall", "f1", "false_positive_rate")},
            "delta": value["delta"], "gate": value["candidate"]["quality_gate"],
            "mandatory_failed": value["candidate"]["mandatory"]["failed"],
        } for name, value in report["splits"].items()},
    }
    print(json.dumps(summary, ensure_ascii=False))
    return 0 if all_pass else 1


if __name__ == "__main__":
    raise SystemExit(main())
