"""Reproduce narrative/task contrast on isolated, synthetic Telegram events."""
import argparse
import csv
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "qa" / "corpus252"
SPLITS = ("development", "holdout", "acceptance", "audit")


def load_pairs(path, normalize):
    with path.open(encoding="utf-8", newline="") as file:
        pairs = list(csv.reader((line for line in file if not line.startswith("#")), delimiter="\t"))
    texts = [normalize(text) for _, _, negative, positive in pairs for text in (negative, positive)]
    if not all(texts) or len(set(texts)) != len(texts):
        raise ValueError("Empty or duplicate sentence in " + path.name)
    if any(role not in ("owner", "peer") for _, role, _, _ in pairs):
        raise ValueError("Invalid role in " + path.name)
    return pairs, set(texts)


def observe(fixture_type, text, role):
    fixture = fixture_type()
    try:
        fixture.setUp()
        message_id = fixture.send(text, sender=11 if role == "owner" else 22)
        return sum(message_id in task["related_ids"] for task in fixture.tasks())
    finally:
        fixture.doCleanups()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT)
    parser.add_argument("--split", choices=SPLITS, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--compare", type=Path)
    args = parser.parse_args()
    sys.path.insert(0, str(args.source.resolve()))
    if os.name == "nt":
        from qa.local_qa_2511 import windows_import_compat
        windows_import_compat()
    from journal_nlp import classify, normalize
    from qa.benchmark_memory_2511 import metrics
    from qa.test_intelligent_memory import MemoryTest

    corpus = CORPUS / f"memory-narration-{args.split}.tsv"
    pairs, texts = load_pairs(corpus, normalize)
    development_pair_count = len(pairs)
    if args.split != "development":
        development, used = load_pairs(CORPUS / "memory-narration-development.tsv", normalize)
        for earlier in SPLITS[1:SPLITS.index(args.split)]:
            _, observed = load_pairs(CORPUS / f"memory-narration-{earlier}.tsv", normalize)
            used |= observed
        development_pair_count = len(development)
        if used & texts:
            raise ValueError("Holdout overlaps development")
    if development_pair_count < 100 or (args.split != "development" and len(pairs) < 40):
        raise ValueError("Narration corpus is smaller than required")

    observations = []
    for index, (category, role, negative, positive) in enumerate(pairs, 1):
        for expected, text in ((False, negative), (True, positive)):
            task_count = observe(MemoryTest, text, role)
            classifier = classify(text, role)
            observations.append(dict(
                id=f"{index:03d}-{'pos' if expected else 'neg'}", category=category,
                expected=expected, action=task_count > 0, tasks=task_count,
                standalone_decision=classifier.decision, standalone_reason=classifier.reason,
            ))
    result = metrics(observations)
    lost = []
    comparison_commit = None
    if args.compare:
        reference = json.loads(args.compare.read_text(encoding="utf-8"))
        if reference["corpus_sha256"] != hashlib.sha256(corpus.read_bytes()).hexdigest() or reference["working_tree_dirty"]:
            raise ValueError("Comparison used a different corpus")
        comparison_commit = reference["source_commit"]
        previously_found = {row["id"] for row in reference["observations"] if row["expected"] and row["action"]}
        lost = [row["id"] for row in observations if row["id"] in previously_found and not row["action"]]
    passed = result["precision"] >= .95 and result["recall"] >= .90 and result["false_positive_rate"] <= .01 and not lost
    report = dict(
        format=1, split=args.split, pairs=len(pairs),
        source_commit=subprocess.check_output(["git", "-C", str(args.source), "rev-parse", "HEAD"], text=True).strip(),
        working_tree_dirty=bool(subprocess.check_output(["git", "-C", str(args.source), "status", "--porcelain"])),
        corpus_sha256=hashlib.sha256(corpus.read_bytes()).hexdigest(), metrics=result,
        comparison_commit=comparison_commit, lost_previous_positives=lost,
        quality_gate="PASS" if passed else "NO_GO",
        external_annotation=False, observations=observations,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: value for key, value in report.items() if key != "observations"}))


if __name__ == "__main__":
    main()
