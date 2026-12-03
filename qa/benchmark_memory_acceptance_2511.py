"""One frozen set of new examples. It was locked before implementing the fix."""
import argparse
import hashlib
import json
from pathlib import Path

from journal_nlp import classify
from qa.benchmark_memory_2511 import metrics

CORPUS = Path(__file__).resolve().parent / "corpus2511/memory-acceptance-20261203.json"
CORPUS_SHA256 = "38a811048dec47dcf07fd07e42e55e2ec6ff599da2398fb53a83c7443bad1c0c"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    raw = CORPUS.read_bytes()
    if hashlib.sha256(raw).hexdigest() != CORPUS_SHA256:
        raise ValueError("Frozen Memory acceptance corpus changed")
    observations = []
    for row in json.loads(raw):
        decision = classify(row["text"], row["role"])
        observations.append(dict(id=row["id"], category=row["category"], expected=row["action_expected"],
                                 action=decision.decision in ("create", "suggest"), reason=decision.reason))
    result = metrics(observations)
    passed = result["precision"] >= .95 and result["recall"] >= .90 and result["false_positive_rate"] <= .01
    report = dict(format=1, corpus_sha256=CORPUS_SHA256, rows=len(observations), metrics=result,
                  quality_gate="PASS" if passed else "NO_GO", independent_of_tuning=True,
                  external_annotation=False, observations=observations)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes((json.dumps(report, ensure_ascii=False, indent=2) + "\n").encode())
    print(json.dumps({k: v for k, v in report.items() if k != "observations"}, indent=2))


if __name__ == "__main__":
    main()
