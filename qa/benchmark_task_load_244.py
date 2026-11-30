"""Actual per-account Memory + simultaneous due delivery, synthetic FakeAPI only."""

import asyncio, json, resource, sys, tempfile, time
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cryptography.fernet import Fernet
import bot_22_experimental as bot
from journal_runtime import Runtime
from qa.test_concurrency import FakeAPI, direct, event


async def exercise(users):
    with tempfile.TemporaryDirectory() as folder:
        keys = {}
        api = FakeAPI()
        with patch.object(
            bot,
            "key_for",
            side_effect=lambda key, path: keys.setdefault(key, Fernet.generate_key()),
        ):
            r = Runtime(
                bot, Path(folder) / "journal-99.sqlite3", Fernet.generate_key(), 99, api
            )
            task = asyncio.create_task(r.run())

            async def until(predicate):
                end = time.monotonic() + 30
                while not predicate():
                    if time.monotonic() > end:
                        raise RuntimeError("Synthetic task load timed out")
                    await asyncio.sleep(0.01)

            try:
                r.ingest(
                    [
                        direct(100 + owner, owner, "/version")
                        for owner in range(11, 11 + users)
                    ]
                )
                await until(lambda: len(api.sent) >= users)
                api.sent.clear()
                started = time.monotonic()
                cpu = time.process_time()
                r.ingest(
                    [
                        event(
                            1000 + owner,
                            owner,
                            1,
                            text=f"Пожалуйста, перепроверь синтетический план {owner} завтра в 18:00",
                        )
                        for owner in range(11, 11 + users)
                    ]
                )
                await until(
                    lambda: (
                        r.db.execute("SELECT count(*) FROM jr_inbox").fetchone()[0] == 0
                    )
                )
                created = time.monotonic() - started
                processing = r.metrics.snapshot()["latency"]["processing_seconds"]
                due = int(time.time()) + 2
                for owner in range(11, 11 + users):

                    def advance(a, o=owner):
                        s = a.store
                        items = s.memory.rows(o)
                        assert len(items) == 1 and items[0]["owner"] == o
                        with s.db:
                            item = items[0]
                            s.memory.discard_delivery(item)
                            item["due"] = due
                            item["status"] = "SCHEDULED"
                            s.memory.write(item)
                            s.memory.projection(o)

                    async with r.owner_locks[owner]:
                        await r.work(owner, advance)
                    r.maintenance_after[owner] = 0
                await until(
                    lambda: (
                        sum(
                            m == "sendMessage"
                            and p.get("text", "").startswith("⏰ Напоминание\n")
                            for _, m, p in api.sent
                        )
                        == users
                    )
                )
                results = []
                for owner in range(11, 11 + users):
                    async with r.owner_locks[owner]:
                        results.append(
                            await r.work(
                                owner,
                                lambda a: a.store.memory.rows(a.store.get("owner")),
                            )
                        )
                assert all(
                    len(items) == 1 and items[0]["status"] == "PENDING"
                    for items in results
                )
                assert (
                    len(
                        {
                            p["chat_id"]
                            for _, m, p in api.sent
                            if p.get("text", "").startswith("⏰ Напоминание\n")
                        }
                    )
                    == users
                )
                return {
                    "users": users,
                    "tasks_created": users,
                    "creation_batch_seconds": created,
                    "processing_seconds": processing,
                    "due_notifications": users,
                    "due_delivery_lag_seconds": max(0, time.time() - due),
                    "cpu_seconds": time.process_time() - cpu,
                    "peak_rss_mib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
                    / 1024,
                    "counts": r.metrics.snapshot()["counts"],
                    "isolation_verified": True,
                }
            finally:
                r.stopping.set()
                await task


if __name__ == "__main__":
    import argparse, subprocess

    p = argparse.ArgumentParser()
    p.add_argument("--one", type=int)
    p.add_argument("--output", type=Path, default=Path("nlp/task-load-244.json"))
    a = p.parse_args()
    if a.one:
        print(json.dumps(asyncio.run(exercise(a.one))))
        raise SystemExit()
    report = {
        "synthetic_only": True,
        "transport": "FakeAPI (no HTTP throttle emulation)",
        "runs": [],
    }
    for n in (2, 5, 10, 25, 50, 100):
        value = json.loads(
            subprocess.check_output(
                [sys.executable, __file__, "--one", str(n)], text=True
            )
        )
        report["runs"].append(value)
        a.output.write_text(json.dumps(report, indent=2) + "\n")
        print(n, "profiles OK", flush=True)
