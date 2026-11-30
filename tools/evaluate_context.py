"""Exercise actual encrypted Memory/archive on synthetic multi-turn fixtures."""

from pathlib import Path
import json, sys, time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from qa.test_intelligent_memory import MemoryTest
from qa.benchmark_concurrency import percentiles

root = Path(__file__).resolve().parents[1]
rows = [
    json.loads(l) for l in (root / "nlp/dialogues-v1.jsonl").read_text().splitlines()
]
errors = []
times = []
splits = {}
for r in rows:
    case = MemoryTest()
    case.setUp()
    try:
        for message in r["messages"]:
            case.now += message["delay_seconds"]
            started = time.perf_counter()
            case.send(message["text"], sender=11 if message["role"] == "owner" else 22)
            times.append(time.perf_counter() - started)
        tasks = case.tasks()
        ok = len(tasks) == r["expected_tasks"] and all(
            t["status"] == r["expected_status"] for t in tasks
        )
        counts = splits.setdefault(r["split"], {"pass": 0, "fail": 0})
        counts["pass" if ok else "fail"] += 1
        if not ok:
            errors.append(
                {
                    "id": r["id"],
                    "actual_count": len(tasks),
                    "actual_status": [t["status"] for t in tasks],
                }
            )
    finally:
        case.doCleanups()
report = {
    "synthetic_only": True,
    "dialogues": len(rows),
    "splits": splits,
    "failures": errors,
    "event_processing_seconds": percentiles(times),
}
(root / "nlp/context-evaluation-v1.json").write_text(
    json.dumps(report, indent=2) + "\n"
)
print(json.dumps(report, indent=2))
raise SystemExit(bool(errors))
