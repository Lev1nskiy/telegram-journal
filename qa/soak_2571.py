"""Isolated synthetic soak test for Telegram Journal 2.5.7.1 RC.

Repeats real Memory decisions and synthetic business-message handling in an
ephemeral profile for the requested duration, measuring RSS growth, temp/SQLite
WAL growth, queue high-water mark, duplicate task growth and p95 latency drift.
It never contacts Telegram, Groq or external LLM/ASR endpoints and is not a
substitute for real production 24-hour observation (that remains NOT_VERIFIED
until owner deployment and actual elapsed time).
"""

from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if os.name == "nt":
    from qa.local_qa_2511 import windows_import_compat
    windows_import_compat()
import resource  # noqa: E402  (after Windows compatibility shim)

from qa.benchmark_reminders_256 import RuntimeFixture  # noqa: E402
from reminders_engine import decide  # noqa: E402

BASE = 1812522600
ZONE = "Europe/Moscow"
CORPUS = (
    ("Купи хлеб завтра", "peer"),
    ("Дай бог", "peer"),
    ("Отправь отчёт до шести", "peer"),
    ("Не дай бог опоздать", "peer"),
    ("Позвони маме вечером", "peer"),
    ("Я завтра отправлю отчёт", "owner"),
    ("Хорошего дня", "peer"),
    ("Забери посылку после обеда", "peer"),
    ("Я тебе завтра напомню", "owner"),
    ("Он сказал: купи хлеб", "peer"),
    ("Проверь сервер через час", "peer"),
    ("Купи, блять, уже этот хлеб", "peer"),
    ("Ты уже оплатил интернет?", "peer"),
    ("Запиши клиента на пятницу", "peer"),
    ("Она сказала, что всё отправит", "peer"),
)


def rss_mib():
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 3)


def pct(values, q):
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, math.ceil(len(ordered) * q) - 1))]


def directory_bytes(path):
    total = 0
    if not path.exists():
        return 0
    for item in path.rglob("*"):
        try:
            if item.is_file() and not item.is_symlink():
                total += item.stat().st_size
        except OSError:
            pass
    return total


def temp_bytes():
    import tempfile
    root = Path(tempfile.gettempdir())
    count = 0
    total = 0
    for item in root.glob("tmp*"):
        try:
            if item.is_file():
                count += 1
                total += item.stat().st_size
        except OSError:
            pass
    return count, total


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--duration", type=int, default=120)
    parser.add_argument("--interval", type=float, default=0.05)
    args = parser.parse_args(argv)
    if not 1 <= args.duration <= 86400:
        raise SystemExit("duration out of bounds")
    fixture = RuntimeFixture(now=BASE)
    observations = []
    errors = []
    latencies = []
    max_queue = 0
    max_tasks = 0
    started = time.monotonic()
    last_obs = started
    iteration = 0
    try:
        chat = fixture.new_chat()
        while time.monotonic() - started < args.duration:
            text, role = CORPUS[iteration % len(CORPUS)]
            stamp = BASE + iteration * 60
            t0 = time.perf_counter()
            try:
                decision = decide(text, role, stamp, ZONE, source_type="text")
                latencies.append((time.perf_counter() - t0) * 1000.0)
                if decision.decision not in ("IGNORE", "CREATE_TASK", "DEFER_DECISION",
                                             "UPDATE_TASK", "COMPLETE_TASK", "CANCEL_TASK"):
                    errors.append(f"unexpected decision {decision.decision}")
                if iteration % 5 == 0:
                    fixture.send(chat, text, role, mid=iteration + 1, stamp=stamp)
                    max_tasks = max(max_tasks, len(fixture.tasks(chat)))
                if iteration % 100 == 99:
                    fixture.clear_queue()
                    fixture.store.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            except Exception as error:  # pragma: no cover - failure path
                errors.append(type(error).__name__ + ":" + str(error)[:120])
                if len(errors) >= 20:
                    break
            queue_count = fixture.store.db.execute("SELECT count(*) FROM queue").fetchone()[0]
            max_queue = max(max_queue, queue_count)
            now = time.monotonic()
            if now - last_obs >= max(1.0, args.duration / 30.0):
                db_dir = fixture.path.parent
                sqlite_bytes = sum((db_dir / name).stat().st_size
                                   for name in os.listdir(db_dir)
                                   if name.endswith((".sqlite3", "-wal", "-shm")))
                temp_count, temp_size = temp_bytes()
                observations.append({
                    "elapsed": round(now - started, 3),
                    "iteration": iteration,
                    "rss_mib": rss_mib(),
                    "sqlite_bytes": sqlite_bytes,
                    "temp_file_count": temp_count,
                    "temp_bytes": temp_size,
                    "queue": queue_count,
                    "tasks": len(fixture.tasks(chat)),
                    "latency_p95_ms": round(pct(latencies[-200:], 0.95), 4),
                })
                last_obs = now
            iteration += 1
            time.sleep(args.interval)
        # Final checkpoint/observation.
        fixture.clear_queue()
        fixture.store.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        final_queue = fixture.store.db.execute("SELECT count(*) FROM queue").fetchone()[0]
        max_queue = max(max_queue, final_queue)
        db_dir = fixture.path.parent
        sqlite_bytes = sum((db_dir / name).stat().st_size
                           for name in os.listdir(db_dir)
                           if name.endswith((".sqlite3", "-wal", "-shm")))
        max_tasks = max(max_tasks, len(fixture.tasks(chat)))
        observations.append({
            "elapsed": round(time.monotonic() - started, 3),
            "iteration": iteration,
            "rss_mib": rss_mib(),
            "sqlite_bytes": sqlite_bytes,
            "temp_file_count": observations[-1]["temp_file_count"] if observations else 0,
            "temp_bytes": observations[-1]["temp_bytes"] if observations else 0,
            "queue": final_queue,
            "tasks": len(fixture.tasks(chat)),
            "latency_p95_ms": round(pct(latencies[-200:], 0.95), 4),
        })
    finally:
        try:
            fixture.close()
        except Exception:
            pass

    first, last = observations[0], observations[-1]
    rss_growth = round(last["rss_mib"] - first["rss_mib"], 3)
    temp_growth = last["temp_bytes"] - first["temp_bytes"]
    p95_first = first["latency_p95_ms"] or 0.0
    p95_last = last["latency_p95_ms"] or 0.0
    p95_drift = round((p95_last - p95_first) / p95_first * 100.0, 2) if p95_first else 0.0
    reasons = []
    if errors:
        reasons.append("errors_present")
    if rss_growth > max(64.0, first["rss_mib"] * 0.25):
        reasons.append("rss_growth_exceeded")
    if temp_growth > 5 * 1024 * 1024:
        reasons.append("temp_growth_exceeded")
    if max_queue > 5000:
        reasons.append("queue_unbounded")
    if p95_drift > 50.0 and p95_last > p95_first + 1.0:
        reasons.append("latency_degradation")
    report = {
        "format": 1,
        "version": "2.5.7.1 RC",
        "synthetic_only": True,
        "duration_requested_seconds": args.duration,
        "duration_actual_seconds": round(time.monotonic() - started, 3),
        "iterations": iteration,
        "decisions": len(latencies),
        "errors": errors[:20],
        "observations": observations,
        "summary": {
            "rss_start_mib": first["rss_mib"],
            "rss_end_mib": last["rss_mib"],
            "rss_growth_mib": rss_growth,
            "sqlite_start_bytes": first["sqlite_bytes"],
            "sqlite_end_bytes": last["sqlite_bytes"],
            "temp_growth_bytes": temp_growth,
            "max_queue": max_queue,
            "max_tasks": max_tasks,
            "latency_p50_ms": round(pct(latencies, 0.50), 4),
            "latency_p95_ms": round(pct(latencies, 0.95), 4),
            "latency_p95_first_window_ms": p95_first,
            "latency_p95_last_window_ms": p95_last,
            "latency_p95_drift_percent": p95_drift,
            "thresholds": {
                "rss_growth_max_mib_or_25pct": "max(64 MiB, 25%)",
                "temp_growth_max_bytes": 5 * 1024 * 1024,
                "queue_high_water_max": 5000,
                "latency_p95_drift_max_percent": 50.0,
            },
        },
        "result": "PASS" if not reasons else "FAIL",
        "failure_reasons": reasons,
        "limitations": [
            "Изолированный синтетический профиль; не доказывает 1000 реальных пользователей или production VPS.",
            "Реальное 24-часовое наблюдение после установки остаётся NOT_VERIFIED до фактического выполнения владельцем.",
            "Telegram/Groq/внешний LLM не вызываются; их устойчивость проверяется отдельными mock/security тестами.",
        ],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8", newline="\n")
    print(json.dumps({"result": report["result"], "iterations": iteration,
                      "duration_actual": report["duration_actual_seconds"],
                      "rss_growth_mib": rss_growth, "max_queue": max_queue,
                      "latency_p95_drift_percent": p95_drift,
                      "failure_reasons": reasons}, ensure_ascii=False))
    return 0 if report["result"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
