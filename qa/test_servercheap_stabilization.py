"""Acceptance tests for gaps discovered in the c0485ea baseline audit."""
import contextlib
import io
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from cryptography.fernet import Fernet

import bot_22_experimental as bot


class StabilizationTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.store = bot.Store(self.db, Fernet.generate_key())
        self.archive = bot.DialogArchive(self.store, bot.MEDIA, bot.notification, bot.format_time)
        self.now = 1800000000
        clock = patch("time.time", return_value=self.now)
        clock.start()
        self.addCleanup(clock.stop)
        with self.db:
            self.store.put(11, "owner")
            self.store.put(True, "conn", "mock")

    def event(self, kind="business_message", **fields):
        message = {"business_connection_id": "mock", "chat": {"type": "private", "id": 22},
                   "from": {"id": 22}, "date": self.now, "message_id": 1, **fields}
        with self.db:
            bot.handle(self.store, {kind: message}, "", None, received_at=self.now)

    def command(self, text):
        with self.db:
            bot.handle(self.store, {"message": {"chat": {"type": "private", "id": 11},
                                               "from": {"id": 11}, "text": text}}, "", None)

    def jobs(self):
        return [self.store.unpack(row[0]) for row in self.db.execute("SELECT job FROM queue ORDER BY id")]

    def test_second_process_lock_blocks_before_database_open(self):
        import fcntl
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            lock = (root / "journal-99.lock").open("a")
            self.addCleanup(lock.close)
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            old_umask = os.umask(0o077)
            try:
                with patch.object(bot, "__file__", str(root / "bot_22_experimental.py")), \
                        patch.object(bot, "read_token", return_value="MOCK"), \
                        patch.object(bot, "telegram", return_value=lambda method: {
                            "id": 99, "can_connect_to_business": True}), \
                        patch.object(bot, "run_connected") as connected:
                    with self.assertRaisesRegex(SystemExit, "Другой процесс"):
                        bot.run()
                    connected.assert_not_called()
            finally:
                os.umask(old_umask)
            self.assertFalse((root / "journal-99.sqlite3").exists())

    def test_revoked_or_pending_legacy_policy_never_enters_legacy_cache(self):
        for stage in ("revoked", "pending"):
            with self.subTest(stage=stage):
                if stage == "revoked":
                    self.command("/archive_off 22")
                    with self.db:
                        self.db.execute("DELETE FROM queue")
                if stage == "pending":
                    self.command("/archive_offer 22 7")
                    with self.db:
                        self.db.execute("DELETE FROM queue")
                self.event(text="must not archive")
                self.event("edited_business_message", text="must not notify", edit_date=self.now)
                self.event("deleted_business_messages", message_ids=[1, 2])
                self.assertIsNone(self.store.get("msg", 22, 1))
                self.assertEqual(self.db.execute("SELECT count(*) FROM ja_messages").fetchone()[0], 0)
                self.assertEqual(self.jobs(), [])
        code = self.store.get("ja_offer", 11, 22)["code"]
        self.event(text="/archive_consent " + code)
        with self.db:
            self.db.execute("DELETE FROM queue")
        self.event(message_id=3, text="agreed text")
        self.event("deleted_business_messages", message_ids=[3, 3])
        self.event("deleted_business_messages", message_ids=[3])
        self.assertEqual(len(self.jobs()), 1)
        self.assertIn("agreed text", self.jobs()[0][1]["text"])

    def test_legacy_replays_and_post_deletion_edits_do_not_resurrect(self):
        # The compatibility handler is tested directly, outside the live router.
        self.store.archive = None
        message = {"business_connection_id": "mock", "chat": {"type": "private", "id": 22},
                   "from": {"id": 22}, "date": self.now, "message_id": 1, "text": "before"}
        with self.db:
            bot.handle_legacy(self.store, 11, "business_message", message, self.now)
            edited = {**message, "text": "after", "edit_date": self.now + 1}
            for _ in range(2):
                bot.handle_legacy(self.store, 11, "edited_business_message", edited, self.now + 1)
        self.assertEqual(len(self.jobs()), 1)
        with self.db:
            self.db.execute("DELETE FROM queue")
            removed = {**message, "message_ids": [1, 1, 2]}
            for _ in range(2):
                bot.handle_legacy(self.store, 11, "deleted_business_messages", removed, self.now + 2)
            bot.handle_legacy(self.store, 11, "edited_business_message", edited, self.now + 3)
        self.assertEqual(len(self.jobs()), 2)
        self.assertTrue(self.store.get("msg", 22, 1)["deleted"])
        self.assertNotIn("Сообщение изменено", repr(self.jobs()))

    def test_legacy_filters_chat_protection_and_nested_synthetic_ttl(self):
        ordinary = {"photo": [{"file_id": "ordinary"}], "chat": {"type": "private"}}
        self.assertEqual(bot.snapshot(ordinary)["media"][2], "ordinary")
        # Protected content (chat or message level) is still stripped.
        protected = [
            {**ordinary, "chat": {"has_protected_content": True}},
            {**ordinary, "has_protected_content": True},
            {"video_note": {"file_id": "restricted"}, "paid_media": {}},
        ]
        for payload in protected:
            with self.subTest(payload=payload):
                result = bot.snapshot(payload)
                self.assertNotIn("media", result)
                self.assertNotIn("restricted", repr(result))
        # One-time media (ttl_seconds) is kept as ordinary media now.
        one_time = [
            {**ordinary, "photo": [{"file_id": "restricted", "ttl_seconds": 5}]},
            {"video_note": {"file_id": "restricted", "ttl_seconds": 5}},
            {**ordinary, "ttl_seconds": 5},
        ]
        for payload in one_time:
            with self.subTest(payload=payload):
                result = bot.snapshot(payload)
                self.assertIn("media", result)

    def test_api_failures_keep_safe_distinct_categories(self):
        secret = "DO_NOT_LEAK_TOKEN_OR_URL"
        cases = [
            (TimeoutError(secret), "timeout", 503),
            (URLError(TimeoutError(secret)), "timeout", 503),
            (URLError(secret), "network", 503),
            (HTTPError("https://invalid/" + secret, 502, secret, {}, io.BytesIO(b"bad gateway")), "http", 502),
            (HTTPError("https://invalid/" + secret, 429, secret, {},
                       io.BytesIO(b'{"ok":false,"error_code":429,"parameters":{"retry_after":9}}')), "http", 429),
        ]
        for error, category, code in cases:
            with self.subTest(category=category, code=code), patch.object(bot, "urlopen", side_effect=error):
                with self.assertRaises(bot.ApiError) as caught:
                    bot.telegram(secret)("getUpdates")
                self.assertEqual((caught.exception.category, caught.exception.code), (category, code))
                self.assertNotIn(secret, str(caught.exception))
                if code == 429:
                    self.assertEqual(caught.exception.retry, 9)

    def test_invalid_api_json_is_retryable_without_payload_leak(self):
        for data in (b"not-json", b"[]", b'{"ok":true}', b'{"ok":false,"error_code":"oops"}',
                     b'{"ok":false,"parameters":{"retry_after":"wrong"}}'):
            with self.subTest(data=data), patch.object(bot, "urlopen") as opened:
                opened.return_value.__enter__.return_value = io.BytesIO(data)
                with self.assertRaises(bot.ApiError) as caught:
                    bot.telegram("MOCK")("getUpdates")
                self.assertEqual((caught.exception.category, caught.exception.code), ("invalid_response", 503))

    def test_slow_delivery_yields_to_polling_before_next_queue_job(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            database = root / "journal-99.sqlite3"
            key = Fernet.generate_key()
            with contextlib.closing(sqlite3.connect(database)) as db:
                store = bot.Store(db, key)
                bot.DialogArchive(store, bot.MEDIA, bot.notification, bot.format_time)
                with db:
                    store.put(11, "owner")
                    for n in range(3):
                        store.say(11, "queued " + str(n))
            elapsed = [100.0]
            sent = []
            polled_at = []

            def call(method, **params):
                if method == "getMe":
                    return {"id": 99, "username": "synthetic", "can_connect_to_business": True}
                if method == "sendMessage":
                    elapsed[0] += 45
                    sent.append(params)
                    return {}
                if method == "getUpdates":
                    polled_at.append(elapsed[0])
                    raise bot.ApiError(409)
                self.fail("unexpected API method")

            old_umask = os.umask(0o077)
            try:
                with patch.object(bot, "__file__", str(root / "bot_22_experimental.py")), \
                        patch.object(bot, "read_token", return_value="MOCK"), \
                        patch.object(bot, "telegram", return_value=call), \
                        patch.object(bot, "key_for", return_value=key), \
                        patch("time.monotonic", side_effect=lambda: elapsed[0]), \
                        contextlib.redirect_stdout(io.StringIO()):
                    with self.assertRaises(bot.ApiError):
                        bot.run_connected_legacy("MOCK", call, {"id": 99})
            finally:
                os.umask(old_umask)
            self.assertEqual(polled_at, [145.0])
            self.assertEqual(len(sent), 1)
            with contextlib.closing(sqlite3.connect(database)) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM queue").fetchone()[0], 2)


if __name__ == "__main__":
    unittest.main()
