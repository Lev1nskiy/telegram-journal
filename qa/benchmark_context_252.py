"""Сравнение именованных cross-message уточнений на замороженных примерах 2.5.2."""
import argparse
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time


def run(source, corpus):
    sys.path.insert(0, str(source))
    if os.name == "nt":
        from qa.local_qa_2511 import windows_import_compat
        windows_import_compat()
    from qa.test_intelligent_memory import MemoryTest
    from journal_nlp import normalize
    from zoneinfo import ZoneInfo

    cases = json.loads(corpus.read_bytes())
    samples = []
    for case in cases:
        fixture = MemoryTest("test_undated_request_owner_commitment_and_peer_delegation")
        fixture.setUp()
        started = time.perf_counter()
        try:
            for step in case["events"]:
                fixture.now += 10
                fixture.send(step["text"], sender=11 if step.get("role") == "owner" else 22,
                             source_type=step.get("modality", "text"))
            tasks = fixture.tasks()
            task_keys = [(item.get("source_mid"), item.get("part"), normalize(item["body"])) for item in tasks]
            accurate = 0
            for token, expected in case["due"].items():
                matches = [item for item in tasks if token in normalize(item["body"])]
                if len(matches) == 1:
                    due = matches[0].get("due")
                    actual = datetime.fromtimestamp(due, ZoneInfo("Europe/Moscow")).isoformat(timespec="minutes") if due else None
                    accurate += actual == expected
            samples.append(dict(id=case["id"], candidate_tasks=len(tasks), expected_tasks=len(case["due"]),
                                accurate=accurate, duplicates=len(task_keys)-len(set(task_keys)),
                                seconds=time.perf_counter()-started))
        finally:
            fixture.doCleanups()
    expected = sum(case["expected_tasks"] for case in samples)
    achieved = sum(case["accurate"] for case in samples)
    task_count = sum(case["candidate_tasks"] for case in samples)
    duplicates = sum(case["duplicates"] for case in samples)
    negatives = [case for case in samples if not case["expected_tasks"]]
    false_positives = sum(bool(case["candidate_tasks"]) for case in negatives)
    sha = subprocess.check_output(["git", "-C", str(source), "rev-parse", "HEAD"], text=True).strip()
    dirty = bool(subprocess.check_output(["git", "-C", str(source), "status", "--porcelain"]))
    return dict(source_commit=sha, working_tree_dirty=dirty, corpus_sha256=hashlib.sha256(corpus.read_bytes()).hexdigest(),
                cases=len(samples), expected_tasks=expected, correctly_resolved=achieved,
                cross_message_resolution=achieved / expected, candidate_tasks=task_count, duplicates=duplicates,
                non_task_cases=len(negatives), false_positives=false_positives,
                scope="SYNTHETIC_SAME_PROFILE_TEXT_AND_TRANSCRIBED_SPEECH", samples=samples)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--corpus", type=Path, default=Path(__file__).with_name("corpus252") / "context-frozen.json")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = run(args.source.resolve(), args.corpus)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
