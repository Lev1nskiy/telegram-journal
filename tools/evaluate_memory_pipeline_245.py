"""Synthetic full Runtime/SQLite/Memory stress, no external Telegram or ASR."""

import argparse, asyncio, json, sys, tempfile, time, resource, random, re
from collections import Counter
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
source = (
    Path(sys.argv[sys.argv.index("--source") + 1]) if "--source" in sys.argv else ROOT
)
sys.path.insert(0, str(source))
import bot_22_experimental as bot
from cryptography.fernet import Fernet
from journal_runtime import Runtime
from qa.test_concurrency import FakeAPI, direct, event


async def exercise(n):
    with tempfile.TemporaryDirectory() as f:
        api = FakeAPI()
        keys = {}
        with patch.object(
            bot,
            "key_for",
            side_effect=lambda key, path: keys.setdefault(key, Fernet.generate_key()),
        ):
            r = Runtime(
                bot, Path(f) / "journal-99.sqlite3", Fernet.generate_key(), 99, api
            )
            runner = asyncio.create_task(r.run())
            start = time.monotonic()
            cpu = time.process_time()

            async def empty():
                until = time.monotonic() + 300
                while r.db.execute("SELECT count(*) FROM jr_inbox").fetchone()[0]:
                    if time.monotonic() > until:
                        raise RuntimeError("bounded synthetic stress timeout")
                    await asyncio.sleep(0.005)

            users = (11, 22, 33, 44, 55)
            r.ingest([direct(o, o, "/start") for o in users])
            await empty()
            expected = {o: set() for o in users}
            trace={}
            negative = [
                row
                for row in map(
                    json.loads,
                    (ROOT / "nlp/v2/dataset-v2.jsonl").read_text().splitlines(),
                )
                if row["label"] == "negative"
            ]
            random.Random(245).shuffle(negative)
            for batch in range(0, n, 100):
                updates = []
                for i in range(batch, min(n, batch + 100)):
                    positive = i % 100 == 99
                    owner = (
                        users[(i // 100) % len(users)]
                        if positive
                        else users[i % len(users)]
                    )
                    mid = i + 1
                    row = negative[i % len(negative)]
                    text = f"Подготовь документ номер {i}" if positive else row["text"]
                    fields = {"text": text}
                    if not positive and row["role"] == "owner":
                        fields["from"] = {"id": owner}
                    trace[(owner,mid)]={"family":"positive" if positive else row["family"],"text":text}
                    if positive:
                        expected[owner].add(mid)
                    updates.append(event(1000 + i, owner, mid, **fields))
                while not r.ingest(updates):
                    await asyncio.sleep(0.01)
                await empty()
            elapsed = time.monotonic() - start
            r.stopping.set()
            await runner
            all_tasks = []
            integrity = []
            notices = [p for _, _, p in api.sent]
            # Read after orderly shutdown, preventing in-flight send/outbox double counting.
            for owner in users:
                path = Path(f) / "accounts-99" / f"journal-99-{owner}.sqlite3"
                account = bot.open_profile(path, keys[f"99-{owner}"])
                s = account.store
                tasks = s.memory.rows(owner)
                all_tasks += tasks
                integrity.append(
                    all(t["owner"] == owner for t in tasks)
                    and s.db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
                )
                notices += [
                    s.unpack(row[0])[1] for row in s.db.execute("SELECT job FROM queue")
                ]
                account.close()
            actual = {
                o: {t["source_mid"] for t in all_tasks if t["owner"] == o}
                for o in users
            }
            by_id = {t["id"]: t for t in all_tasks}
            notifications = Counter()
            unmatched = 0
            for p in notices:
                text = p.get("text", "")
                match = re.search(r"(?:ID:\s*|/forget_)([0-9a-f]{12})", text)
                if match:
                    if match[1] in by_id:
                        notifications[match[1]] += 1
                    else:
                        unmatched += 1

            def wrong(t):
                return t["source_mid"] not in expected[t["owner"]]

            false_notifications = (
                sum(
                    count if wrong(by_id[ident]) else max(0, count - 1)
                    for ident, count in notifications.items()
                )
                + unmatched
            )
            return {
                "errors":[{**trace[(t["owner"],t["source_mid"])],"intent":t["intent"],"status":t["status"],"body":t["body"]} for t in all_tasks if wrong(t) and t["status"]!="NEEDS_CONFIRMATION"][:20],
                "false_suggestion_families":dict(Counter(trace[(t["owner"],t["source_mid"])]["family"] for t in all_tasks if wrong(t) and t["status"]=="NEEDS_CONFIRMATION")),
                "version": bot.VERSION,
                "mock_network_only": True,
                "messages": n,
                "users": len(users),
                "ordinary_pool_unique": len(negative),
                "expected_tasks": sum(map(len, expected.values())),
                "actual_tasks": len(all_tasks),
                "auto_tasks": sum(
                    t["status"] != "NEEDS_CONFIRMATION" for t in all_tasks
                ),
                "proposals": sum(
                    t["status"] == "NEEDS_CONFIRMATION" for t in all_tasks
                ),
                "false_auto_tasks": sum(
                    wrong(t) and t["status"] != "NEEDS_CONFIRMATION" for t in all_tasks
                ),
                "false_proposals": sum(
                    wrong(t) and t["status"] == "NEEDS_CONFIRMATION" for t in all_tasks
                ),
                "missing_tasks": sum(len(expected[o] - actual[o]) for o in users),
                "unexpected_terminal_tasks": sum(
                    not wrong(t) and t["status"] in ("COMPLETED", "CANCELLED")
                    for t in all_tasks
                ),
                "task_notifications": sum(notifications.values()) + unmatched,
                "false_notifications": false_notifications,
                "false_notifications_per_1000_ordinary": false_notifications
                * 1000
                / (n - sum(map(len, expected.values()))),
                "isolation_and_integrity": all(integrity),
                "wall_seconds": elapsed,
                "cpu_seconds": time.process_time() - cpu,
                "peak_rss_mib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
                / 1024,
            }


async def main():
    p = argparse.ArgumentParser()
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--sizes", default="1000,5000,10000")
    p.add_argument("--source", type=Path)
    a = p.parse_args()
    rows = []
    for n in map(int, a.sizes.split(",")):
        rows.append(await exercise(n))
        print(json.dumps(rows[-1]), flush=True)
    a.output.write_text(json.dumps(rows, indent=2) + "\n")


if __name__ == "__main__":
    asyncio.run(main())
