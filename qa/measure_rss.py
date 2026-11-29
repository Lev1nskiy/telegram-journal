import importlib.util
import os
import resource
import sqlite3
import sys
import time
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile
from io import BytesIO

from cryptography.fernet import Fernet

path = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(path.parent))
spec = importlib.util.spec_from_file_location("measured_bot", path)
bot = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bot)

if sys.argv[2] == "archive":
    started = time.perf_counter()
    stamp = int(time.time())
    with TemporaryDirectory() as folder:
        database = Path(folder) / "measured.sqlite3"
        with closing(sqlite3.connect(database)) as db:
            store = bot.Store(db, Fernet.generate_key())
            archive = bot.DialogArchive(store, bot.MEDIA, bot.notification, bot.format_time, database.parent)
            with db:
                store.put(11, "owner")
                store.put(True, "conn", "mock")
                store.put({"mode": "active", "cid": "mock", "since": stamp, "days": 7},
                          "ja_policy", 11, 22)
            chat = {"type": "private", "id": 22}
            for mid in range(1, 1001):
                event = {"business_connection_id": "mock", "chat": chat,
                         "from": {"id": 22}, "message_id": mid, "date": stamp, "text": "benchmark"}
                if mid <= 2:
                    event["photo"] = [{"file_id": "large" if mid == 1 else "small"}]
                with db:
                    bot.handle(store, {"business_message": event}, "", None, received_at=stamp)

            def fetch(file_id, limit):
                size = (20 if file_id == "large" else 2) * 1024**2
                assert limit >= size
                return os.urandom(size), "jpg"

            try:
                while archive.step(fetch):
                    archive.future[1].result(timeout=10)
            finally:
                archive.close()
            with db:
                bot.handle(store, {"deleted_business_messages": {
                    "business_connection_id": "mock", "chat": chat, "message_ids": [1, 2],
                }}, "", None, received_at=stamp)
                archive.command(11, "/archive_export 22")
            sizes = {}

            def send(method, _upload=None, **data):
                if _upload is None:
                    return
                if method == "sendDocument":
                    with ZipFile(BytesIO(_upload[2])) as bundle:
                        assert len(bundle.namelist()) == 2 and "journal.json" in bundle.namelist()
                sizes[method] = max(sizes.get(method, 0), len(bot.multipart(data, _upload)[0]))

            queued = db.execute("SELECT count(*) FROM queue").fetchone()[0]
            while store.deliver(send):
                pass
            assert queued == 5 and sizes["sendPhoto"] >= 20 * 1024**2 and sizes["sendDocument"] >= 2 * 1024**2
            assert db.execute("SELECT count(*) FROM queue").fetchone()[0] == 0
            print(f"{bot.VERSION}: events=1000 queued={queued} remaining=0 "
                  f"database={database.stat().st_size / 1024**2:.2f} MiB "
                  f"elapsed={time.perf_counter() - started:.2f} s "
                  f"peak_RSS={resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024:.2f} MiB")
    sys.exit(0)

db = sqlite3.connect(":memory:")
store = bot.Store(db, Fernet.generate_key())
with db:
    store.put(11, "owner")
    store.put(True, "conn", "mock")
debug = None
if bot.VERSION != "2.1":
    debug = bot.Diagnostics(22, lambda line: None)
    if sys.argv[2] == "on":
        debug.command("/debug_on")
for mid in range(1, 1001):
    msg = {"business_connection_id": "mock", "chat": {"id": 22, "type": "private"},
           "from": {"id": 22}, "message_id": mid, "date": 1_800_000_000,
           "photo": [{"file_id": "x", "file_unique_id": "y"}]}
    event = {"update_id": mid, "business_message": msg}
    with db:
        bot.handle(store, event, "", None)
    if debug is not None:
        debug.observe(store, event, 1_800_000_000)
print(f"{bot.VERSION}, debug={sys.argv[2]}, rows={debug.written if debug else 0}, peak_RSS={resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024:.2f} MiB")
