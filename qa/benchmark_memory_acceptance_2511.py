"""Frozen examples held out from development of the Memory rule."""
import argparse
import hashlib
import json
import re
from pathlib import Path

from journal_nlp import classify
from qa.benchmark_memory_2511 import metrics

CORPUS = Path(__file__).resolve().parent / "corpus2511/memory-acceptance-20261203.json"
CORPUS_SHA256 = "3f15d5d6340164f26783a5ad87150845243d9d96d4d52c2ea26589d35aec413b"


def canonical(text):
    return " ".join(re.findall(r"\w+", text.casefold().replace("ё", "е")))


def check_overlap(rows):
    root = CORPUS.parents[2]
    phrases = {canonical(row["text"]) for row in rows}
    if "" in phrases or len(phrases) != len(rows):
        raise ValueError("Memory acceptance contains a duplicate or empty phrase")
    for folder in (root / "qa", root / "nlp"):
        for path in folder.rglob("*.jsonl"):
            for line in path.read_bytes().splitlines():
                row = json.loads(line)
                values = [row.get("text")]
                values.extend(item.get("text") for item in row.get("messages") or [] if isinstance(item, dict))
                if any(isinstance(text, str) and canonical(text) in phrases for text in values):
                    raise ValueError("Memory acceptance overlaps " + path.name)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    raw = CORPUS.read_bytes()
    if hashlib.sha256(raw).hexdigest() != CORPUS_SHA256:
        raise ValueError("Frozen Memory acceptance corpus changed")
    rows = json.loads(raw)
    check_overlap(rows)
    observations = []
    for row in rows:
        decision = classify(row["text"], row["role"])
        observations.append(dict(id=row["id"], category=row["category"], expected=row["action_expected"],
                                 action=decision.decision in ("create", "suggest"), reason=decision.reason))
    result = metrics(observations)
    passed = result["precision"] >= .95 and result["recall"] >= .90 and result["false_positive_rate"] <= .01
    report = dict(format=1, corpus_sha256=CORPUS_SHA256, rows=len(observations), metrics=result,
                  quality_gate="PASS" if passed else "NO_GO", independent_of_tuning=True,
                  exact_overlap_with_repository_jsonl=0, external_annotation=False, observations=observations)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes((json.dumps(report, ensure_ascii=False, indent=2) + "\n").encode())
    print(json.dumps({k: v for k, v in report.items() if k != "observations"}, indent=2))


if __name__ == "__main__":
    main()
