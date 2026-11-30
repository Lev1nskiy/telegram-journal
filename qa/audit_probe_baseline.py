"""Reproduce known baseline gaps offline; this is not a release acceptance suite.

Run from any folder: python qa/audit_probe_baseline.py
Only an in-memory database and synthetic events are used. No Telegram calls.
"""
import json
import argparse
import sqlite3
import sys
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from cryptography.fernet import Fernet

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--source-dir", type=Path, default=Path(__file__).resolve().parents[1])
args = parser.parse_args()
sys.path.insert(0, str(args.source_dir.resolve()))
import bot_22_experimental as bot
from dialog_archive import DialogArchive


@contextmanager
def journal():
    db = sqlite3.connect(":memory:")
    try:
        store = bot.Store(db, Fernet.generate_key())
        DialogArchive(store, bot.MEDIA, bot.notification, bot.format_time)
        with db:
            store.put(11, "owner")
            store.put(True, "conn", "synthetic-connection")
        yield store
    finally:
        db.close()


def event(store, kind="business_message", **extra):
    message = {
        "business_connection_id": "synthetic-connection",
        "chat": {"id": 22, "type": "private"},
        "from": {"id": 22, "first_name": "Synthetic sender"},
        "message_id": 1, "date": 1800000000, **extra,
    }
    with store.db:
        bot.handle(store, {kind: message}, "", None, received_at=1800000000)


def jobs(store):
    return [store.unpack(blob) for (blob,) in store.db.execute("SELECT job FROM queue ORDER BY id")]


def run():
    if bot.VERSION != "2.2.3 Probe":
        raise SystemExit("This script characterizes c0485ea; use --source-dir pointing to that checkout. "
                         "For the corrected candidate run unittest discover -s qa.")
    findings = []
    with patch("time.time", return_value=1800000000):
        with journal() as store:
            event(store, text="synthetic message without archive consent")
            assert store.archive.policy(11, 22) == {}
            cached = store.get("msg", 22, 1)
            assert cached and cached["body"] == "synthetic message without archive consent"
            findings.append({"id": "A01", "reproduced": True,
                             "observation": "Legacy fallback stores a message without an active archive policy."})

        with journal() as store:
            event(store, text="synthetic message")
            event(store, "deleted_business_messages", message_ids=[1])
            event(store, "deleted_business_messages", message_ids=[1])
            notices = [p["text"] for method, p in jobs(store) if method == "sendMessage"]
            assert len(notices) == 2 and "Копии нет" in notices[1]
            findings.append({"id": "A02", "reproduced": True, "notifications": len(notices),
                             "observation": "Repeating a legacy deletion produces an additional unknown-copy notice."})

        with journal() as store:
            event(store, photo=[{"file_id": "synthetic-id", "ttl_seconds": 5}])
            cached = store.get("msg", 22, 1)
            assert cached and cached.get("media")
            findings.append({"id": "A03a", "reproduced": True,
                             "observation": "Synthetic nested TTL is not excluded by the legacy snapshot path; no bytes fetched."})

        with journal() as store:
            event(store, chat={"id": 22, "type": "private", "has_protected_content": True},
                  photo=[{"file_id": "synthetic-id"}])
            cached = store.get("msg", 22, 1)
            assert cached and cached.get("media")
            findings.append({"id": "A03b", "reproduced": True,
                             "observation": "Chat-level protection is not excluded by the legacy snapshot path; no bytes fetched."})

        with journal() as store:
            with store.db:
                store.put({"mode": "active", "cid": "synthetic-connection", "since": 1800000000, "days": 1},
                          "ja_policy", 11, 22)
            event(store, text="synthetic message")
            event(store, "deleted_business_messages", message_ids=[1])
            deliveries = []

            def accepted_then_timeout(method, **payload):
                # Simulates acceptance at Telegram followed by a lost HTTP response.
                deliveries.append(method)
                if len(deliveries) == 1:
                    raise bot.ApiError(503)

            assert store.deliver(accepted_then_timeout)
            with patch("time.time", return_value=1800000100):
                assert store.deliver(accepted_then_timeout)
            assert len(deliveries) == 2
            findings.append({"id": "A04", "reproduced": True, "simulated_acceptances": len(deliveries),
                             "observation": "A lost send response followed by retry can duplicate an accepted notification."})

    print(json.dumps({"version": bot.VERSION, "scope": "offline synthetic baseline characterization",
                      "live_telegram": False, "findings": findings}, indent=2))


if __name__ == "__main__":
    run()
