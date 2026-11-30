"""Verify upgrade and code rollback using the actual c0485ea implementation.

Supply a checkout of the old code. All data is synthetic and temporary.
"""
import argparse
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile

from cryptography.fernet import Fernet


CREATE = '''
import sqlite3, sys, time
sys.path.insert(0, sys.argv[1])
import bot_22_experimental as bot
from dialog_archive import DialogArchive
assert bot.VERSION == "2.2.3 Probe"
db = sqlite3.connect(sys.argv[2])
store = bot.Store(db, open(sys.argv[3], "rb").read())
archive = DialogArchive(store, bot.MEDIA, bot.notification, bot.format_time)
now = int(time.time())
with db:
    store.put(11, "owner")
    store.put([123, now], "cursor")
    store.put(True, "conn", "synthetic-connection")
    policy = {"mode": "active", "cid": "synthetic-connection", "since": now-10, "days": 7}
    store.put(policy, "ja_policy", 11, 22)
    store.put({"body": "synthetic legacy", "sender": "test"}, "msg", 33, 1, expires_at=now+86400)
    archive.capture(11, archive.scope(11, 22), "business_message", {
        "business_connection_id": "synthetic-connection", "chat": {"id": 22, "type": "private"},
        "message_id": 1, "date": now, "from": {"id": 22}, "caption": "synthetic caption",
        "photo": [{"file_id": "synthetic-file"}]}, policy, now)
class Result:
    def result(self): return b"synthetic attachment bytes", "jpg"
archive.finish_fetch(1, Result(), now)
with db:
    boundary = archive.queue_boundary()
    store.say(11, "synthetic queued notification")
    archive.tag(boundary, archive.scope(11, 22), now+86400)
archive.close()
db.close()
'''

CHECK = '''
import hashlib, sqlite3, sys
sys.path.insert(0, sys.argv[1])
import bot_22_experimental as bot
from dialog_archive import DialogArchive
db = sqlite3.connect(sys.argv[2])
key = open(sys.argv[3], "rb").read()
if sys.argv[4] == "upgrade":
    from journal_accounts import Accounts
    account = bot.open_profile(__import__('pathlib').Path(sys.argv[2]), key)
    accounts = Accounts(account.store, account, None, bot.handle, bot.ApiError, bot.UPDATES[2:])
    assert accounts.registered(11)
    accounts.close()
store = bot.Store(db, key)
archive = DialogArchive(store, bot.MEDIA, bot.notification, bot.format_time)
assert store.get("owner") == 11
assert store.get("cursor")[0] == 123
assert store.get("conn", "synthetic-connection") is True
assert store.get("ja_policy", 11, 22)["mode"] == "active"
assert archive.version(1)["message_text"] == "synthetic caption"
assert archive.open_media(1)[1] == b"synthetic attachment bytes"
assert db.execute("SELECT count(*) FROM queue").fetchone()[0] == 1
assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
archive.close()
db.close()
'''


def fingerprint(path):
    import sqlite3
    from contextlib import closing
    with closing(sqlite3.connect(path)) as db:
        digest = hashlib.sha256()
        for table in ("state", "queue", "ja_messages", "ja_versions", "ja_queue", "ja_cache", "ja_delivery"):
            for row in db.execute(f'SELECT * FROM "{table}" ORDER BY 1'):
                digest.update(repr(row).encode())
        return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-dir", type=Path, required=True)
    args = parser.parse_args()
    baseline = str(args.baseline_dir.resolve())
    candidate = str(Path(__file__).resolve().parents[1])
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        database, key_path = root / "journal.sqlite3", root / "original.key"
        key = Fernet.generate_key()
        key_path.write_bytes(key)
        def invoke(code, source, mode):
            subprocess.run([sys.executable, "-c", code, source, str(database), str(key_path), mode],
                           check=True, cwd=root)
        invoke(CREATE, baseline, "create")
        before = fingerprint(database)
        invoke(CHECK, candidate, "upgrade")
        assert fingerprint(database) == before, "Existing encrypted records changed during upgrade"
        invoke(CHECK, baseline, "rollback")
        assert fingerprint(database) == before, "Code rollback changed existing records"
        assert key_path.read_bytes() == key, "Encryption key changed"
    print("PASS: actual 2.2.3 Probe upgrade, encrypted rows, owner, cursor, media, queue, original key and code rollback")


if __name__ == "__main__":
    main()
