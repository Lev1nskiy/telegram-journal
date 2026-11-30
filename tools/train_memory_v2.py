"""Stage-A candidate model; validation-only threshold selection, safe JSON weights."""

import sys, json, time, gzip, hashlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.pipeline import FeatureUnion, Pipeline
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    classification_report,
    confusion_matrix,
    precision_recall_fscore_support,
)
from journal_nlp import normalize, classify

ROOT = Path(__file__).resolve().parents[1]
folder = ROOT / "nlp/v2"
rows = [json.loads(l) for l in (folder / "dataset-v2.jsonl").read_text().splitlines()]
sets = {
    s: [r for r in rows if r["split"] == s] for s in ("train", "validation", "test")
}
for a in sets:
    for b in sets:
        if a != b:
            assert not {r["family"] for r in sets[a]} & {r["family"] for r in sets[b]}


def feature(r):
    return r["role"] + " " + normalize(r["text"]) + " "


m = Pipeline(
    [
        (
            "features",
            FeatureUnion(
                [
                    (
                        "word",
                        TfidfVectorizer(
                            ngram_range=(1, 2), min_df=3, max_features=3000
                        ),
                    ),
                    (
                        "char",
                        TfidfVectorizer(
                            analyzer="char",
                            ngram_range=(3, 5),
                            min_df=3,
                            max_features=6000,
                        ),
                    ),
                ]
            ),
        ),
        (
            "clf",
            LogisticRegression(
                C=1, max_iter=400, random_state=245, class_weight="balanced"
            ),
        ),
    ]
)
start = time.perf_counter()
m.fit([feature(r) for r in sets["train"]], [r["label"] for r in sets["train"]])
elapsed = time.perf_counter() - start
labels = m.named_steps["clf"].classes_.tolist()
thresholds = []
validation = m.predict_proba([feature(r) for r in sets["validation"]])
index = labels.index("positive")
for threshold in (0.5, 0.6, 0.7, 0.8, 0.85, 0.9, 0.95, 0.98):
    pred = validation[:, index] >= threshold
    gold = [r["label"] == "positive" for r in sets["validation"]]
    p, r, f, _ = precision_recall_fscore_support(
        gold, pred, average="binary", zero_division=0
    )
    thresholds.append(dict(threshold=threshold, precision=p, recall=r, f1=f))
qualified = [r for r in thresholds if r["precision"] >= 0.98]
chosen = (
    max(qualified, key=lambda r: (r["recall"], r["threshold"]))
    if qualified
    else max(thresholds, key=lambda r: r["f1"])
)
report = {
    "training_seconds": elapsed,
    "threshold_selection": "validation only",
    "grid": thresholds,
    "selected": chosen,
    "probability_calibrated": False,
    "labels": labels,
    "results": {},
}
for split in ("validation", "test"):
    data = sets[split]
    gold = [r["label"] for r in data]
    pred = m.predict([feature(r) for r in data])
    report["results"][split] = {
        "classification": classification_report(
            gold, pred, zero_division=0, output_dict=True
        ),
        "confusion_matrix": confusion_matrix(gold, pred, labels=labels).tolist(),
    }
    # Full rule/gate decision measured separately; model not allowed to promote rejection.
    decisions = [classify(r["text"], r["role"], mode="strict").decision for r in data]
    g = [r["label"] == "positive" for r in data]
    p, r, f, _ = precision_recall_fscore_support(
        g, [d == "create" for d in decisions], average="binary", zero_division=0
    )
    report["results"][split]["runtime_gate"] = {
        "precision": p,
        "recall": r,
        "f1": f,
        "confusion_matrix": confusion_matrix(
            g, [d == "create" for d in decisions], labels=[False, True]
        ).tolist(),
        "suggestions": sum(d == "suggest" for d in decisions),
    }
report["runtime_selected"] = "morphology_and_semantic_gate"
report["selection_reason"] = (
    "Stage A model is evaluated but cannot replace deterministic exclusions; 20k factored corpus insufficient proof of improved live precision. No broad ML promotion."
)
clf = m.named_steps["clf"]
artifact = {
    "format": 1,
    "morph_features": False,
    "version": "task-eligibility-v2",
    "classes": labels,
    "coef": clf.coef_.tolist(),
    "intercept": clf.intercept_.tolist(),
    "vectorizers": [],
}
for _, v in m.named_steps["features"].transformer_list:
    artifact["vectorizers"].append(
        {
            "analyzer": v.analyzer,
            "ngram_range": list(v.ngram_range),
            "idf": v.idf_.tolist(),
            "vocabulary": {k: int(i) for k, i in v.vocabulary_.items()},
        }
    )
raw = gzip.compress(
    json.dumps(artifact, ensure_ascii=False, separators=(",", ":")).encode(), mtime=0
)
(folder / "eligibility-v2.json.gz").write_bytes(raw)
(folder / "model.sha256").write_text(hashlib.sha256(raw).hexdigest() + "\n")
(folder / "evaluation.json").write_text(
    json.dumps(report, ensure_ascii=False, indent=2) + "\n"
)
print(json.dumps(report, ensure_ascii=False, indent=2))
