"""Frozen operational decision evaluation; model training stays offline."""

import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from journal_nlp import classify, temporal
from tools.evaluate_nlp import measure, STAMP

root = Path(__file__).resolve().parents[1]
rows = [json.loads(l) for l in (root / "nlp/dataset-v1.jsonl").read_text().splitlines()]
result = {
    "runtime": "morphology + guarded tfidf_logistic",
    "thresholds": {"explicit_request": 0.85, "suggestion_only": 0.9},
    "thresholds_calibrated_probability": False,
    "test_not_live": True,
    "metrics": {},
}
for split in ("validation", "test"):
    data = [r for r in rows if r["split"] == split]
    decisions = [classify(r["text"], r["role"]) for r in data]
    gold = [r["expected_decision"] == "create" for r in data]
    pred = [
        d.decision == "create"
        and temporal(r["text"], STAMP).precision
        not in ("unknown", "ambiguous", "invalid")
        for r, d in zip(data, decisions)
    ]
    result["metrics"][split] = measure(gold, pred)
    result["metrics"][split]["assignee_accuracy"] = sum(
        d.assignee == r["assignee"] for r, d in zip(data, decisions)
    ) / len(data)
(root / "nlp/runtime-evaluation-v1.json").write_text(
    json.dumps(result, indent=2) + "\n"
)
print(json.dumps(result, indent=2))
