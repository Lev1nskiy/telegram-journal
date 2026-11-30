import contextlib
import io
import json
import os
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from cryptography.fernet import Fernet, InvalidToken

import bot_22_experimental as bot
from journal_accounts import Accounts


class PublicAccountsTest(unittest.TestCase):
    def test_account_consent_codes_and_revocation_are_isolated(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            primary = bot.open_profile(root / "primary.db", Fernet.generate_key())
            profiles = {}

            def factory(owner, existing):
                profile = bot.open_profile(root / f"{owner}.db", Fernet.generate_key())
                with profile.store.db:
                    profile.store.put(owner, "owner")
                profiles[owner] = profile
                return profile

            router = Accounts(primary.store, primary, factory, bot.handle, bot.ApiError, bot.UPDATES[2:])
            counter = [0]
            stamp = int(time.time())

            def process(payload):
                counter[0] += 1
                router.process({"update_id": counter[0], **payload}, None, stamp)

            def direct(owner, text):
                process({"message": {"chat": {"id": owner, "type": "private"},
                                     "from": {"id": owner}, "text": text}})

            def incoming(cid, text, mid):
                process({"business_message": {"business_connection_id": cid, "chat": {"id": 22, "type": "private"},
                         "from": {"id": 22}, "message_id": mid, "date": stamp, "text": text}})

            try:
                for owner in (11, 33):
                    direct(owner, "/start")
                    process({"business_connection": {"id": str(owner), "user": {"id": owner}, "is_enabled": True}})
                    incoming(str(owner), "before consent", 1)
                    direct(owner, "/archive_offer 22 7")
                first, second = profiles[11].store, profiles[33].store
                second_code = second.get("ja_offer", 33, 22)["code"]
                incoming("11", "/archive_consent " + second_code, 2)
                self.assertEqual(first.archive.policy(11, 22), {})
                self.assertEqual(second.archive.policy(33, 22), {})
                for owner, store in ((11, first), (33, second)):
                    code = store.get("ja_offer", owner, 22)["code"]
                    incoming(str(owner), "/archive_consent " + code, 3)
                    incoming(str(owner), "content " + str(owner), 4)
                incoming("33", "/archive_revoke", 5)
                incoming("33", "after revoke", 6)
                self.assertEqual(second.db.execute("SELECT count(*) FROM ja_versions").fetchone()[0], 0)
                self.assertEqual(first.archive.version(1)["message_text"], "content 11")
                queued = repr([second.unpack(row[0]) for row in second.db.execute("SELECT job FROM queue")])
                self.assertNotIn("content 33", queued)
                self.assertIsNone(second.get("msg", 22, 6))
                process({"business_connection": {"id": "11", "user": {"id": 11}, "is_enabled": False}})
                incoming("11", "after disconnect", 7)
                self.assertEqual(first.db.execute("SELECT count(*) FROM ja_versions").fetchone()[0], 1)
            finally:
                router.close()

    def test_one_polling_stream_registers_two_users_and_keeps_old_archive_private(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            primary_path = folder / "journal-99.sqlite3"
            legacy_key = Fernet.generate_key()
            stamp = int(time.time())
            primary = bot.open_profile(primary_path, legacy_key)
            with primary.store.db:
                primary.store.put(11, "owner")
                primary.store.put([100, stamp], "cursor")
                primary.store.put(True, "conn", "old")
                primary.store.put({"mode": "active", "cid": "old", "since": stamp - 30, "days": 7},
                                  "ja_policy", 11, 22)
            primary.close()
            keys = {99: legacy_key}
            sent, reads = [], []

            def key_for(value, path):
                return keys.setdefault(value, Fernet.generate_key())

            def direct(update_id, owner, text, kind="private"):
                return {"update_id": update_id, "message": {"chat": {"id": owner, "type": kind},
                        "from": {"id": owner}, "text": text}}

            def business(update_id, kind, cid, text="", **extra):
                return {"update_id": update_id, kind: {"business_connection_id": cid, "message_id": 7,
                        "chat": {"type": "private", "id": 22}, "from": {"id": 22},
                        "date": stamp, "text": text, **extra}}

            def api(method, **payload):
                if method == "getMe":
                    return {"id": 99, "can_connect_to_business": True}
                if method == "getBusinessConnection":
                    return {"id": "old", "user": {"id": 11}, "is_enabled": True}
                if method == "getUpdates":
                    reads.append(payload["offset"])
                    if len(reads) == 1:
                        return [
                            direct(100, 44, "/start", "group"),
                            direct(101, 33, "/help"),
                            {"update_id": 102, "business_connection": {
                                "id": "new", "user": {"id": 33}, "is_enabled": True}},
                            direct(103, 33, "/archive_offer 22 7"),
                            business(104, "business_message", "old", "legacy private"),
                        ]
                    if len(reads) == 2:
                        with contextlib.closing(sqlite3.connect(folder / "accounts-99/journal-99-33.sqlite3")) as db:
                            offer = bot.Store(db, keys["99-33"]).get("ja_offer", 33, 22)
                        return [
                            business(105, "business_message", "new", "/archive_consent " + offer["code"], message_id=6),
                            business(106, "business_message", "new", "new account private"),
                            business(107, "edited_business_message", "new", "new edited", edit_date=stamp + 1),
                            business(108, "deleted_business_messages", "old", message_ids=[7]),
                            direct(109, 11, "/archive_export 22"),
                            direct(110, 33, "/archive_export 22"),
                        ]
                    if len(reads) < 10:
                        if len([1 for name, _ in sent if name == "sendDocument"]) == 2:
                            raise bot.ApiError(409)
                        clock[0] += 30
                        return []
                    raise bot.ApiError(409)
                sent.append((method, payload))
                return {}

            clock = [stamp]
            umask = os.umask(0o077)
            try:
                with patch.object(bot, "__file__", str(folder / "bot.py")), \
                        patch.object(bot, "read_token", return_value="MOCK"), \
                        patch.object(bot, "telegram", return_value=api), \
                        patch.object(bot, "key_for", side_effect=key_for), \
                        patch("time.time", side_effect=lambda: clock[0]), \
                        contextlib.redirect_stdout(io.StringIO()):
                    with self.assertRaisesRegex(bot.ApiError, "409"):
                        bot.run_connected_legacy("MOCK", api, {"id": 99})
            finally:
                os.umask(umask)
            self.assertEqual(reads[:3], [100, 105, 111])
            self.assertFalse((folder / "accounts-99/journal-99-44.sqlite3").exists())
            exports = {}
            for method, payload in sent:
                if method == "sendDocument":
                    with ZipFile(io.BytesIO(payload["_upload"][2])) as bundle:
                        exports[payload["chat_id"]] = json.loads(bundle.read("journal.json"))
            self.assertEqual(set(exports), {11, 33})
            self.assertIn("legacy private", repr(exports[11]))
            self.assertNotIn("new account private", repr(exports[11]))
            self.assertIn("new edited", repr(exports[33]))
            self.assertNotIn("legacy private", repr(exports[33]))
            database = folder / "accounts-99/journal-99-33.sqlite3"
            with contextlib.closing(sqlite3.connect(database)) as db:
                (blob,) = db.execute("SELECT data FROM ja_versions LIMIT 1").fetchone()
            self.assertNotEqual(legacy_key, keys["99-33"])
            with self.assertRaises(InvalidToken):
                Fernet(legacy_key).decrypt(blob)

    def test_replay_after_tenant_commit_keeps_a_single_welcome(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            primary = bot.open_profile(folder / "primary.db", Fernet.generate_key())
            key = Fernet.generate_key()

            def open_account(owner, existing):
                profile = bot.open_profile(folder / "tenant.db", key)
                with profile.store.db:
                    profile.store.put(owner, "owner")
                return profile

            router = Accounts(primary.store, primary, open_account, bot.handle, bot.ApiError, bot.UPDATES[2:])
            try:
                update = {"update_id": 12, "message": {"chat": {"type": "private", "id": 33},
                          "from": {"id": 33}, "text": "/start"}}
                with patch.object(primary.store, "put", side_effect=RuntimeError("simulated interruption")):
                    with self.assertRaisesRegex(RuntimeError, "simulated interruption"):
                        router.process(update, None, time.time())
                self.assertFalse(router.registered(33))
                router.process(update, None, time.time())
                self.assertTrue(router.registered(33))
                self.assertEqual(router.get(33).store.db.execute("SELECT count(*) FROM queue").fetchone()[0], 1)
            finally:
                router.close()
