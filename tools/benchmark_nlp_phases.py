"""Bounded cold/warm local NLP and maximum configured context, synthetic only."""

import sys, time, json, resource, hashlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from journal_nlp import classify, temporal, morphology, normalize
from journal_classifier import model
from qa.benchmark_concurrency import percentiles
from qa.test_intelligent_memory import MemoryTest

root = Path(__file__).resolve().parents[1]
report = {"synthetic_only": True, "python": sys.version, "phases": {}}
start = time.perf_counter()
classify("Купи молоко", "peer")
report["cold_morphology_seconds"] = time.perf_counter() - start
start = time.perf_counter()
model()
report["cold_model_seconds"] = time.perf_counter() - start
texts = [
    "Подготовь презентацию завтра в 18:00",
    "Сможешь скинуть файл завтра?",
    "Не покупай молоко",
    "По поводу обсуждения: напомни мне оплатить интернет",
]
functions = {
    "normalize": lambda i: normalize(texts[i % 4]),
    "morphology_uncached": lambda i: morphology.__wrapped__(
        ["перепроверь", "созвонись", "согласуйте", "распечатай"][i % 4]
    ),
    "morphology_cached": lambda i: morphology("перепроверь"),
    "intent": lambda i: classify(texts[i % 4], "peer" if i % 2 else "owner"),
    "model_only": lambda i: model().predict(normalize(texts[i % 4]), "peer"),
    "temporal": lambda i: temporal(texts[i % 4], 1796032800),
}
cpu = time.process_time()
for name, fn in functions.items():
    samples = []
    for i in range(600):
        start = time.perf_counter()
        fn(i)
        samples.append(time.perf_counter() - start)
    report["phases"][name] = {**percentiles(samples), "samples": len(samples)}
case = MemoryTest()
case.setUp()
try:
    values = []
    for i in range(100):
        start = time.perf_counter()
        case.send(f"Проверь синтетический сервер номер {i}")
        values.append(time.perf_counter() - start)
    report["task_creation"] = {**percentiles(values), "created": len(case.tasks())}
finally:
    case.doCleanups()
case = MemoryTest()
case.setUp()
try:
    with case.store.db:
        for mid in range(1, 4992):
            text = (
                "Завтра в 18:00 встреча"
                if mid == 1
                else "Синтетическая обычная реплика"
            )
            msg = {
                "message_id": mid,
                "business_connection_id": "abc",
                "date": case.now,
                "text": text,
                "chat": {"id": 22, "type": "private"},
                "from": {"id": 22},
            }
            case.store.archive.capture(
                11,
                case.store.archive.scope(11, 22),
                "business_message",
                msg,
                case.store.archive.policy(11, 22),
                case.now,
            )
        case.store.put([5000, 720], "memory_context", 11, 22)
    case.mid = 5000
    start = time.perf_counter()
    case.send("Договорились по встрече", sender=11)
    report["maximum_context"] = {
        "configured_messages": 5000,
        "archived_messages": 4991,
        "seconds": time.perf_counter() - start,
        "tasks": len(case.tasks()),
    }
finally:
    case.doCleanups()
report["cpu_seconds"] = time.process_time() - cpu
report["peak_rss_mib"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
report["source_sha256"] = {
    p: hashlib.sha256((root / p).read_bytes()).hexdigest()
    for p in (
        "journal_nlp.py",
        "memory_tasks.py",
        "journal_classifier.py",
        "journal_memory.py",
    )
}
(root / "nlp/phase-benchmark-244.json").write_text(json.dumps(report, indent=2) + "\n")
print(json.dumps(report, indent=2))
