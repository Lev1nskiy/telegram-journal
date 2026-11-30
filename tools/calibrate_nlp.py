"""Rank threshold sensitivity using validation only, no private or test messages."""

from pathlib import Path
import sys, json

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from journal_classifier import model
from journal_nlp import normalize

root = Path(__file__).resolve().parents[1]
rows = [json.loads(l) for l in (root / "nlp/dataset-v1.jsonl").read_text().splitlines()]
values = []
for r in rows:
    if r["split"] == "validation" and "напомни" in normalize(r["text"]).split():
        label, rank = model().predict(normalize(r["text"]), r["role"])
        values.append((r["intent"] == "explicit_reminder", label, rank))
report = []
for threshold in (0.5, 0.55, 0.65, 0.75, 0.85, 0.9, 0.95):
    tp = sum(
        g and label == "explicit_reminder" and rank >= threshold
        for g, label, rank in values
    )
    fp = sum(
        not g and label == "explicit_reminder" and rank >= threshold
        for g, label, rank in values
    )
    positive = sum(g for g, _, _ in values)
    report.append(
        {
            "threshold": threshold,
            "precision": tp / max(1, tp + fp),
            "recall": tp / max(1, positive),
            "samples": len(values),
        }
    )
best = max(
    (r for r in report if r["precision"] >= 0.95),
    key=lambda r: (r["recall"], r["threshold"]),
)
(root / "nlp/calibration-v1.json").write_text(
    json.dumps(
        {
            "split": "validation",
            "probability_calibrated": False,
            "grid": report,
            "selected": best,
        },
        indent=2,
    )
    + "\n"
)
assert best["threshold"] == 0.85
print("Selected validation rank threshold", best["threshold"])
