"""Offline model comparison on synthetic grouped splits. Never reads profile data."""

import json
import sys
import time
import hashlib
import re
from pathlib import Path
from collections import Counter
import numpy as np
from sklearn.pipeline import Pipeline, FeatureUnion
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    precision_recall_fscore_support,
    confusion_matrix,
    accuracy_score,
)

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from journal_nlp import classify_rules as classify, temporal, morphology, normalize
from journal_memory import parse_reminder

ROOT = Path(__file__).resolve().parents[1]
STAMP = 1796032800


def features(row, morph=False):
    text = normalize(row["text"])
    tokens = text.split()
    extra = []
    if morph:
        for word in tokens:
            p = morphology(word.strip(",.!?;:«»"))
            if p:
                extra.extend(
                    (p[0][0], "mood_" + str(p[0][2]), "person_" + str(p[0][3]))
                )
    return row["role"] + " " + text + " " + " ".join(extra)


def auto(row, decision):
    return decision == "create" and temporal(row["text"], STAMP).precision != "unknown"


def measure(gold, pred):
    p, r, f, _ = precision_recall_fscore_support(
        gold, pred, average="binary", zero_division=0
    )
    tn, fp, fn, tp = confusion_matrix(gold, pred, labels=[False, True]).ravel()
    return {
        "precision": float(p),
        "recall": float(r),
        "f1": float(f),
        "false_positive_rate": float(fp / max(1, fp + tn)),
        "false_negative_rate": float(fn / max(1, fn + tp)),
        "tp": int(tp),
        "fp": int(fp),
        "fn": int(fn),
        "tn": int(tn),
    }


def extended_rules(row):
    t = normalize(row["text"])
    if re.search(
        r'[«»"]|\b(?:не|отбой|готово|сделано|если|может быть|когда-нибудь|сказал|он должен|она должна)\b',
        t,
    ):
        return False
    if "напомни" in t:
        return auto(row, "create")
    if row["role"] == "owner":
        return auto(row, "create") and bool(
            re.search(r"\b(?:я (?:отправлю|заберу|оплачу|напишу)|мне нужно|надо)\b", t)
        )
    return auto(row, "create") and bool(
        re.search(
            r"\b(?:сделай|купи|проверь|отправь|подготовь|оплати|забери|напиши|закажи|загрузи|скачай|закончи|принеси|забронируй|сможешь)\b",
            t,
        )
    )


def main():
    rows = [
        json.loads(l) for l in (ROOT / "nlp/dataset-v1.jsonl").read_text().splitlines()
    ]
    sets = {
        s: [r for r in rows if r["split"] == s] for s in ("train", "validation", "test")
    }
    for a in sets:
        for b in sets:
            if a != b:
                assert not {r["group"] for r in sets[a]} & {r["group"] for r in sets[b]}
    stats = {}
    models = {}
    for morph in (False, True):
        name = "tfidf_logistic" if not morph else "hybrid_logistic"
        model = Pipeline(
            [
                (
                    "features",
                    FeatureUnion(
                        [
                            ("word", TfidfVectorizer(ngram_range=(1, 2), min_df=2)),
                            (
                                "char",
                                TfidfVectorizer(
                                    analyzer="char",
                                    ngram_range=(3, 5),
                                    min_df=3,
                                    max_features=12000,
                                ),
                            ),
                        ]
                    ),
                ),
                (
                    "classifier",
                    LogisticRegression(C=1.0, max_iter=1000, random_state=244),
                ),
            ]
        )
        started = time.perf_counter()
        model.fit(
            [features(r, morph) for r in sets["train"]],
            [r["intent"] for r in sets["train"]],
        )
        models[name] = (model, morph)
        stats[name] = {"training_seconds": time.perf_counter() - started}
    for split in ("validation", "test"):
        data = sets[split]
        gold = [r["expected_decision"] == "create" for r in data]
        decisions = [classify(r["text"], r["role"]) for r in data]
        predicted = {
            "regex_baseline": [
                r["role"] == "owner" and parse_reminder(r["text"], STAMP) is not None
                for r in data
            ],
            "extended_rules": [extended_rules(r) for r in data],
            "morphology_rules": [auto(r, d.decision) for r, d in zip(data, decisions)],
        }
        for name, (model, morph) in models.items():
            labels = model.predict([features(r, morph) for r in data])
            predicted[name] = [
                auto(r, "create")
                if label
                in ("instruction", "request", "explicit_reminder", "obligation")
                or label == "commitment"
                and r["role"] == "owner"
                else False
                for r, label in zip(data, labels)
            ]
            stats[name][split + "_intent_accuracy"] = float(
                accuracy_score([r["intent"] for r in data], labels)
            )
        for name, values in predicted.items():
            stats.setdefault(name, {})[split] = measure(gold, values)
        stats.setdefault("morphology_rules", {})[split + "_intent_accuracy"] = float(
            accuracy_score([r["intent"] for r in data], [d.intent for d in decisions])
        )
        stats["morphology_rules"][split + "_assignee_accuracy"] = float(
            accuracy_score(
                [r["assignee"] for r in data], [d.assignee for d in decisions]
            )
        )
    # Choice uses validation only; ML must raise F1 by >= .02 without worse precision.
    rule = stats["morphology_rules"]["validation"]
    eligible = [
        name
        for name in models
        if stats[name]["validation"]["f1"] >= rule["f1"] + 0.02
        and stats[name]["validation"]["precision"] >= max(0.95, rule["precision"])
    ]
    selected = (
        max(eligible, key=lambda n: stats[n]["validation"]["f1"])
        if eligible
        else "morphology_rules"
    )
    # Safe JSON coefficients for reproducibility; candidate is not loaded into the server automatically.
    model, morph = models[selected] if selected in models else models["hybrid_logistic"]
    union = model.named_steps["features"]
    clf = model.named_steps["classifier"]
    artifact = {
        "format": 1,
        "morph_features": morph,
        "version": "synthetic-intent-v1",
        "runtime_selected": selected,
        "classes": clf.classes_.tolist(),
        "intercept": clf.intercept_.tolist(),
        "coef": clf.coef_.tolist(),
        "vectorizers": [
            {
                "name": name,
                "vocabulary": {k: int(x) for k, x in v.vocabulary_.items()},
                "idf": v.idf_.tolist(),
                "analyzer": v.analyzer,
                "ngram_range": v.ngram_range,
            }
            for name, v in union.transformer_list
        ],
    }
    import gzip

    raw = json.dumps(artifact, separators=(",", ":")).encode()
    with (ROOT / "nlp/intent-v1.json.gz").open("wb") as output:
        with gzip.GzipFile(fileobj=output, mode="wb", mtime=0) as zipped:
            zipped.write(raw)
    (ROOT / "nlp/model-v1.sha256").write_text(
        hashlib.sha256((ROOT / "nlp/intent-v1.json.gz").read_bytes()).hexdigest() + "\n"
    )
    report = {
        "dataset_version": 1,
        "dataset_sha256": hashlib.sha256(
            (ROOT / "nlp/dataset-v1.jsonl").read_bytes()
        ).hexdigest(),
        "splits": {s: len(v) for s, v in sets.items()},
        "grouped_split": True,
        "private_data_used": False,
        "model_choice_validation_only": selected,
        "runtime": "morphology_rules",
        "metrics": stats,
        "limitations": [
            "Synthetic template corpus is not live quality.",
            "Heuristic confidence is not calibrated probability.",
            "Groups prevent exact construction reuse, not all semantic similarity.",
            "No online learning or external NLP services.",
        ],
    }
    (ROOT / "nlp/evaluation-v1.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
