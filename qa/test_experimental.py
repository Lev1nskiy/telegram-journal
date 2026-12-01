import contextlib
import importlib.util
import io
import json
import os
import re
import sqlite3
import tempfile
import unittest
from pathlib import Path
from html import unescape
from unittest.mock import patch

from cryptography.fernet import Fernet

import bot_22_experimental as bot
import journal_diagnostics as diag

OWNER = 11
CHAT = 22
CONN = "mock-bound-connection"
MARKER = "NEVER_SHOW_SECRET_TEXT_OR_FILES"
CLOCK = 1_800_000_000


def message(mid=1, **extra):
    value = {
        "business_connection_id": CONN, "message_id": mid,
        "chat": {"id": CHAT, "type": "private", "first_name": MARKER},
        "from": {"id": CHAT, "first_name": MARKER}, "date": CLOCK,
    }
    value.update(extra)
    return value


class Experimental(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.store = bot.Store(self.db, Fernet.generate_key())
        with self.db:
            self.store.put(OWNER, "owner")
            self.store.put(True, "conn", CONN)
        self.lines = []
        self.debug = diag.Diagnostics(CHAT, self.lines.append)
        self.api = []

    def apply(self, update, diagnostics=None):
        diagnostics = diagnostics or self.debug
        with self.db:
            bot.handle(self.store, update, "", self.call, diagnostics)
        diagnostics.observe(self.store, update, CLOCK)

    def call(self, method, **payload):
        self.api.append((method, payload))
        raise AssertionError(method)

    def command(self, text, sender=OWNER, chat_type="private"):
        self.apply({"message": {
            "chat": {"type": chat_type, "id": sender},
            "from": {"id": sender}, "text": text,
        }})

    def drain(self):
        result = []
        while self.store.deliver(lambda method, **kwargs: result.append((method, kwargs))):
            pass
        return result

    def test_gates_limits_and_configuration(self):
        self.apply({"update_id": 1, "business_message": message(text=MARKER)})
        self.assertEqual(self.lines, [])
        self.command("/debug_on", 12)
        self.command("/debug_on", OWNER, "group")
        self.assertFalse(self.debug.active())
        self.assertEqual(self.drain(), [])
        self.command("/debug_status")
        self.assertIn("выключена", self.drain()[0][1]["text"])
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / ".journal-debug-chat"
            self.assertIsNone(diag.Diagnostics.from_file(config).test_chat)
            config.write_bytes(b"\xff")
            self.assertIsNone(diag.Diagnostics.from_file(config).test_chat)
            config.write_text("22\n")
            self.assertFalse(diag.Diagnostics.from_file(config).active())
            self.assertEqual(diag.Diagnostics.from_file(config).test_chat, CHAT)
        self.command("/debug_on")
        self.apply({"update_id": 2, "business_message": message(
            chat={"id": 33, "type": "private"}, **{"from": {"id": 33}})})
        with self.db:
            self.store.put(False, "conn", "disabled")
        self.apply({"update_id": 3, "business_message": message(business_connection_id="disabled")})
        self.assertEqual(self.lines, [])
        self.command("/debug_off")
        self.assertFalse(self.debug.active())
        with patch.object(diag.time, "monotonic", return_value=100.0):
            self.command("/debug_on")
        with patch.object(diag.time, "monotonic", return_value=100.0 + diag.SESSION_SECONDS):
            self.assertFalse(self.debug.active())
        self.command("/debug_on")
        self.debug.written = diag.SESSION_ROWS
        self.assertFalse(self.debug.active())

    def test_normal_media_keeps_identical_notifications_when_debug_is_on(self):
        self.command("/debug_on")
        self.drain()
        for mid, field, method in [(10, "photo", "sendPhoto"),
                                   (20, "video", "sendVideo"),
                                   (30, "video_note", "sendVideoNote")]:
            ordinary = {"file_id": MARKER, "file_unique_id": MARKER, "file_name": MARKER}
            media = {field: [ordinary] if field == "photo" else ordinary}
            self.apply({"update_id": mid, "business_message": message(mid, **media)})
            self.assertEqual(self.drain(), [])
            self.apply({"update_id": mid + 1, "edited_business_message": message(mid, caption="test", **media)})
            self.apply({"update_id": mid + 2, "deleted_business_messages": {
                "chat": message()["chat"], "message_ids": [mid], "business_connection_id": CONN}})
            output = self.drain()
            self.assertEqual([name for name, _ in output], ["sendMessage", method, "sendMessage", method])
            self.assertEqual(output[-1][1][field], MARKER)
            records = list(map(json.loads, self.lines[-3:]))
            self.assertEqual([row["event"] for row in records], list(diag.EVENTS))
            self.assertTrue(records[0]["message"][field]["file_id"])
            self.assertEqual(records[-1]["message_ids"], [mid])
        self.assertNotIn(MARKER, "".join(self.lines))
        self.assertEqual(self.api, [])

    def test_synthetic_ephemeral_reply_shapes_not_live_results(self):
        self.command("/debug_on")
        self.drain()
        for ix, field in enumerate(diag.MEDIA, 1):
            first = 10 * ix
            # Possible shapes only. Telegram must be measured independently.
            outgoing = {"from": {"id": OWNER}, "text": MARKER}
            nested = {"message_id": first, "has_protected_content": True,
                      field: [] if field == "photo" else None}
            before = {"update_id": first + 1, "business_message": message(
                first + 1, reply_to_message=nested, **outgoing)}
            self.apply(before)
            self.debug.observe(self.store, before, CLOCK)
            self.apply({"update_id": first + 2, "edited_business_message": message(
                first + 1, **outgoing)})
            self.apply({"update_id": first + 3, "business_message": message(
                first + 3, external_reply={"origin": MARKER, "message_id": first,
                                          "has_protected_content": True}, **outgoing)})
            rows = list(map(json.loads, self.lines[-3:]))
            self.assertEqual(rows[0]["reply_to_message"]["message_id"], first)
            self.assertFalse(rows[0]["reply_to_message"][field]["file_id"])
            self.assertNotIn("reply_to_message", rows[1])
            self.assertEqual(rows[2]["external_reply"]["message_id"], first)
            self.assertNotIn("origin", rows[2]["external_reply"])
        self.assertEqual(len(self.lines), 9)
        self.assertNotIn(MARKER, "".join(self.lines))
        self.assertEqual(self.drain(), [])
        self.assertEqual(self.api, [])

    def test_nulls_and_diagnostic_output_failure_do_not_break_journal(self):
        self.command("/debug_on")
        self.drain()
        payload = message(reply_to_message=None, external_reply=12)
        self.debug.observe(self.store, {"update_id": 1, "business_message": payload}, CLOCK)
        record = json.loads(self.lines[0])
        self.assertFalse(record["reply_to_message"]["object"])
        self.assertFalse(record["external_reply"]["object"])
        self.debug.observe(self.store, {"business_message": {}}, CLOCK)
        self.assertEqual(len(self.lines), 1)
        self.debug.emit = unittest.mock.Mock(side_effect=OSError(MARKER))
        self.apply({"update_id": 2, "business_message": message(text="original")})
        self.assertFalse(self.debug.active())
        self.command("/debug_status")
        self.assertIn("Ошибок: 1", self.drain()[0][1]["text"])
        self.apply({"update_id": 3, "edited_business_message": message(text="edited")})
        self.assertIn("original", self.drain()[0][1]["text"])

    def test_protected_media_does_not_enter_attachment_queue(self):
        self.command("/debug_on")
        self.drain()
        self.apply({"update_id": 0, "business_message": message(
            0, video_note={"file_id": MARKER})})
        self.assertIsNone(self.store.get("msg", CHAT, 0))
        self.assertEqual(json.loads(self.lines[0])["message"]["message_id"], 0)
        self.assertEqual(self.drain(), [])
        self.apply({"update_id": 1, "business_message": message(
            has_protected_content=True, photo=[{"file_id": MARKER}])})
        self.apply({"update_id": 2, "deleted_business_messages": {
            "chat": message()["chat"], "message_ids": [1], "business_connection_id": CONN}})
        jobs = self.drain()
        self.assertEqual(len(jobs), 1)
        self.assertIn("Защищённое содержимое", jobs[0][1]["text"])
        self.assertNotIn(MARKER, "".join(self.lines))

    def test_authorization_api_errors_keep_existing_behavior(self):
        self.command("/debug_on")
        self.drain()
        incoming = {"business_message": message(business_connection_id="unseen", text="test")}
        for status in (400, 403):
            with self.db:
                bot.handle(self.store, incoming, "", unittest.mock.Mock(side_effect=bot.ApiError(status)), self.debug)
            self.debug.observe(self.store, incoming, CLOCK)
        self.assertEqual(self.lines, [])
        self.assertEqual(self.drain(), [])
        with self.assertRaises(bot.ApiError):
            with self.db:
                bot.handle(self.store, incoming, "", unittest.mock.Mock(side_effect=bot.ApiError(503)), self.debug)

    def test_notification_quotes_author_and_times(self):
        sent, edited, removed = 1795564800, 1795564860, 1795564920
        peer = {"id": CHAT, "first_name": "A & <B>", "username": "demo_person"}
        source = {"from": peer, "date": sent}
        self.apply({"business_message": message(text="a < b", **source)})
        self.assertEqual(self.drain(), [])
        self.apply({"edited_business_message": message(text="a & b", edit_date=edited, **source)})
        payload = self.drain()[0][1]
        self.assertEqual(payload["parse_mode"], "HTML")
        self.assertIn("A &amp; &lt;B&gt; (@demo_person)", payload["text"])
        self.assertIn("Было · отправлено 25.11.2026, 03:00:00", payload["text"])
        self.assertIn("Стало · изменено 25.11.2026, 03:01:00", payload["text"])
        self.assertIn("<blockquote>a &lt; b</blockquote>", payload["text"])
        self.assertIn("<blockquote>a &amp; b</blockquote>", payload["text"])
        with self.db:
            self.store.put({"sender": "Старое имя", "body": "старая запись"}, "msg", CHAT, 2)
            bot.handle(self.store, {"deleted_business_messages": {
                "chat": message()["chat"], "message_ids": [1, 2], "business_connection_id": CONN,
            }}, "", self.call, received_at=removed)
        current, legacy = [data["text"] for _, data in self.drain()]
        self.assertIn("A &amp; &lt;B&gt; (@demo_person)", current)
        self.assertIn("Отправлено · 25.11.2026, 03:00:00", current)
        self.assertIn("Удаление зафиксировано · 25.11.2026, 03:02:00", current)
        self.assertIn("<blockquote>a &amp; b</blockquote>", current)
        self.assertIn("Отправлено · время неизвестно", legacy)

    def test_long_quotes_fit_and_preserve_text(self):
        before = "🌿<&" * 1300
        after = ">" * 4000
        self.apply({"business_message": message(text=before)})
        self.apply({"edited_business_message": message(text=after)})
        payloads = [data["text"] for _, data in self.drain()]
        self.assertGreater(len(payloads), 1)
        for payload in payloads:
            self.assertEqual(payload.count("<blockquote>"), payload.count("</blockquote>"))
            visible = unescape(re.sub(r"</?(?:b|blockquote)>", "", payload))
            self.assertLessEqual(len(visible.encode("utf-16-le")) // 2, 4096)
        chunks = re.findall(r"<blockquote>(.*?)</blockquote>", "".join(payloads), re.S)
        self.assertEqual("".join(map(unescape, chunks)), before + after)

    def test_main_loop_ignores_diagnostic_sink_failure_and_keeps_cursor(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".journal-debug-chat").write_text(str(CHAT))
            dbpath = root / "journal-99.sqlite3"
            key = Fernet.generate_key()
            with contextlib.closing(sqlite3.connect(dbpath)) as db:
                store = bot.Store(db, key)
                with db:
                    store.put(OWNER, "owner")
                    store.put(True, "conn", CONN)
                    store.put({"mode": "active", "cid": CONN, "since": CLOCK - 1, "days": 1},
                              "ja_policy", OWNER, CHAT)

            batch = [
                {"update_id": 5, "message": {"chat": {"type": "private", "id": OWNER},
                                             "from": {"id": OWNER}, "text": "/debug_on"}},
                {"update_id": 6, "business_message": message(text="one")},
                {"update_id": 7, "edited_business_message": message(text="two")},
            ]
            offsets = []
            sent = []
            def fake_call(method, **payload):
                if method == "getMe":
                    return {"id": 99, "username": "mockbot", "can_connect_to_business": True}
                if method == "getBusinessConnection":
                    return {"id": CONN, "user": {"id": OWNER}, "is_enabled": True}
                if method == "getUpdates":
                    self.assertEqual(payload["allowed_updates"], bot.UPDATES)
                    offsets.append(payload["offset"])
                    if len(offsets) == 1:
                        return batch
                    raise bot.ApiError(409)
                if method == "sendMessage":
                    sent.append(payload["text"])
                    return {}
                raise AssertionError(method)

            original_umask = os.umask(0o077)
            try:
                with patch.object(bot, "__file__", str(root / "bot.py")),                      patch.object(bot, "read_token", return_value="MOCK_TOKEN"),                      patch.object(bot, "telegram", return_value=fake_call),                      patch.object(bot, "key_for", return_value=key),                      patch.object(diag.Diagnostics, "console", side_effect=OSError(MARKER)),                      contextlib.redirect_stdout(io.StringIO()) as output:
                    with self.assertRaisesRegex(bot.ApiError, "409"):
                        bot.run_connected_legacy("MOCK", fake_call, {"id": 99})
            finally:
                os.umask(original_umask)
            self.assertEqual(offsets, [0, 8])
            self.assertEqual(len(sent), 2)
            # UI 2.0 preserves both source texts while decorating the precise diff.
            from html import unescape
            plain = unescape(re.sub(r"<[^>]+>", "", sent[1]))
            self.assertIn("one", plain)
            self.assertIn("two", plain)
            self.assertIn("Было", plain)
            self.assertIn("Стало", plain)
            self.assertIn(bot.VERSION, output.getvalue())
            self.assertNotIn(MARKER, output.getvalue())


if __name__ == "__main__":
    unittest.main()
