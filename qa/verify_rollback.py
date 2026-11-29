"""Restore a synthetic 2.1 backup and verify 2.1 can read 2.2 state."""
import importlib.util
import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path

from cryptography.fernet import Fernet

import bot_22_experimental as bot
from dialog_archive import DialogArchive


def restore(source, destination):
    with closing(sqlite3.connect(source)) as original:
        with closing(sqlite3.connect(destination)) as snapshot:
            original.backup(snapshot)


baseline = Path(sys.argv[1]).resolve()
spec = importlib.util.spec_from_file_location("baseline21", baseline)
v21 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(v21)
assert v21.VERSION == "2.1"
key = Fernet.generate_key()
with tempfile.TemporaryDirectory() as directory:
    work = Path(directory) / "work.db"
    before = Path(directory) / "before.db"
    recovered = Path(directory) / "recovered.db"
    with closing(sqlite3.connect(work)) as db:
        store = v21.Store(db, key)
        with db:
            store.put(11, "owner")
            store.put(True, "conn", "test")
            store.put(86400, "manual_timer", 22)
            store.put([123, 1000.0], "cursor")
            store.put({"body": "test", "sender": "test"}, "msg", 22, 1)
            store.say(11, "test queued before update")
        original_schema = db.execute("SELECT sql FROM sqlite_master ORDER BY name").fetchall()
    restore(work, before)
    with closing(sqlite3.connect(work)) as db:
        store = bot.Store(db, key)
        DialogArchive(store, bot.MEDIA, bot.notification, bot.format_time)
        with db:
            store.put([124, 1001.0], "cursor")
            store.put({"body": "new", "sender": "test"}, "msg", 22, 2)
        assert db.execute("SELECT sql FROM sqlite_master WHERE name NOT LIKE 'ja_%' "
                          "AND name NOT LIKE 'sqlite_autoindex_ja_%' AND name!='sqlite_sequence' "
                          "ORDER BY name").fetchall() == original_schema
    with closing(sqlite3.connect(work)) as db:
        store = v21.Store(db, key)
        assert store.get("cursor") == [124, 1001.0]
        assert store.get("msg", 22, 2)["body"] == "new"
    restore(before, recovered)
    with closing(sqlite3.connect(recovered)) as db:
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        store = v21.Store(db, key)
        assert store.get("owner") == 11 and store.get("conn", "test") is True
        assert store.get("manual_timer", 22) == 86400
        assert store.get("cursor") == [123, 1000.0]
        assert store.get("msg", 22, 1)["body"] == "test"
        sent = []
        assert store.deliver(lambda method, **kwargs: sent.append(kwargs["text"]))
        assert sent == ["test queued before update"]
print("OK: 2.1 reads 2.2 SQLite state; pre-upgrade backup restores encrypted state and queue.")
