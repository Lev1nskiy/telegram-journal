import csv
import io
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from cryptography.fernet import Fernet

import archive_media
import bot_22_experimental as bot
from dialog_archive import DAY, DialogArchive
from event_inspector import EventInspector


class ArchiveTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.key = Fernet.generate_key()
        self.path = Path(self.tmp.name) / "test.sqlite3"
        self.now = 1795564800
        self.clock = patch("time.time", side_effect=lambda: self.now)
        self.clock.start()
        self.addCleanup(self.clock.stop)
        self.open()
        with self.db:
            self.store.put(11, "owner")
            self.store.put(True, "conn", "abc")
            self.store.put(True, "conn", "def")
        self.addCleanup(lambda: self.db.close())

    def open(self):
        self.db = sqlite3.connect(self.path)
        self.store = bot.Store(self.db, self.key)
        self.archive = DialogArchive(self.store, bot.MEDIA, bot.notification, bot.format_time)

    def event(self, update):
        def fail(method, **kwargs):
            raise AssertionError(method)
        with self.db:
            bot.handle(self.store, update, "", fail, received_at=self.now)

    def dm(self, text, owner=11):
        self.event({"message": {"chat": {"id": owner, "type": "private"},
                                "from": {"id": owner}, "text": text}})

    def message(self, mid, *, chat=22, author=None, cid="abc", kind="business_message", **fields):
        self.event({kind: {"business_connection_id": cid, "chat": {"type": "private", "id": chat},
                           "from": {"id": author or chat, "username": "demo_tag"},
                           "message_id": mid, "date": self.now, **fields}})

    def delete(self, ids, chat=22, cid="abc"):
        self.event({"deleted_business_messages": {
            "business_connection_id": cid, "chat": {"type": "private", "id": chat}, "message_ids": ids}})

    def legacy_message(self, mid, *, chat=22, kind="business_message", **fields):
        # Seed records produced by an older installation, without depending on
        # the now-closed automatic fallback in the live Business router.
        record = {"business_connection_id": "abc", "chat": {"type": "private", "id": chat},
                  "from": {"id": chat}, "message_id": mid, "date": self.now, **fields}
        with self.db:
            boundary = self.archive.queue_boundary()
            bot.handle_legacy(self.store, 11, kind, record, self.now)
            self.archive.tag(boundary, self.archive.scope(11, chat), self.now + DAY)

    def queue(self):
        result = []
        while self.store.deliver(lambda method, **data: result.append((method, data))):
            pass
        return result

    def offer(self, chat=22, days=7):
        self.dm(f"/archive_offer {chat} {days}")
        code = self.store.get("ja_offer", 11, chat)["code"]
        self.queue()
        return code

    def grant(self, chat=22, cid="abc", days=7):
        self.message(999, chat=chat, cid=cid, text="/archive_consent " + self.offer(chat, days))
        self.now += 1  # Subsequent fixture messages belong to a later Telegram second.
        self.queue()

    def export(self, chat=22, page=1):
        return self.archive.export(self.archive.scope(11, chat), page, self.now)

    def inspect_zip(self, raw):
        with ZipFile(io.BytesIO(raw)) as bundle:
            return json.loads(bundle.read("journal.json")), bundle.namelist()

    def test_consent_replay_edit_delete_restart_and_scope(self):
        code = self.offer()
        self.message(1, text="before consent 🧪")
        self.message(10, chat=33, text="/archive_consent " + code)
        self.message(11, author=11, text="/archive_consent " + code)
        self.assertFalse(self.archive.policy(11, 22))
        self.message(12, text="/archive_consent " + code)
        self.queue()
        self.now += 10
        self.message(2, text="private first version")
        self.message(2, text="private first version")
        self.message(3, author=11, text="outgoing")
        self.message(2, cid="def", text="other connection")
        self.assertEqual(self.queue(), [])
        sent = self.now
        self.now += 120
        for _ in range(2):
            self.message(2, kind="edited_business_message", date=sent, edit_date=self.now, text="second version")
        self.assertEqual(len(self.queue()), 1)
        self.delete([3, 2, 2, 77])
        self.assertEqual(len(self.queue()), 3)
        self.db.close()
        self.open()
        self.delete([2, 3, 77])
        self.assertEqual(self.queue(), [])
        self.dm("/archive_export 22", owner=22)
        self.assertEqual(self.queue(), [])
        self.dm("/archive_export 22")
        method, upload = self.queue()[0]
        self.assertEqual(method, "sendDocument")
        data, _ = self.inspect_zip(upload["_upload"][2])
        versions = [v for item in data["messages"] for v in item["versions"]]
        self.assertEqual([v["message_text"] for v in versions], ["private first version", "second version", "outgoing"])
        self.assertTrue(all(item["is_deleted"] for item in data["messages"]))
        self.assertEqual(data["messages"][0]["deletion_observed_at"], self.now)
        self.assertNotIn(b"private first version", self.path.read_bytes())

    def test_full_media_matrix_upload_retry_and_encrypted_bytes(self):
        self.grant()
        for index, medium in enumerate(bot.MEDIA, 1):
            shape = {"file_id": f"allowed{index}", "file_unique_id": "private-file-id"}
            self.message(index, caption="caption", **{medium: [shape] if medium == "photo" else shape})
        self.assertEqual(self.queue(), [])
        asked = []
        def fetch(file_id, size):
            asked.append(file_id)
            if len(asked) == 1:
                raise bot.ApiError(429, 1)
            return ("BINARY_FILE_" + file_id).encode(), "bin"
        for _ in range(12):
            self.archive.step(fetch)
            if self.archive.future is not None:
                self.archive.future[1].exception(timeout=2)
            self.now += 60
        self.archive.close()
        self.assertEqual(len(asked), len(bot.MEDIA) + 1)
        self.assertNotIn(b"BINARY_FILE_", self.path.read_bytes())
        self.delete(list(range(1, len(bot.MEDIA) + 1)))
        jobs = self.queue()
        self.assertEqual([name for name, _ in jobs[1::2]], [method for method, _ in bot.MEDIA.values()])
        self.assertTrue(all("_upload" in params for _, params in jobs[1::2]))
        archive, names = self.inspect_zip(self.export())
        self.assertEqual(len(names), len(bot.MEDIA) + 1)
        self.assertTrue(all(item["versions"][0]["media_path"] for item in archive["messages"]))
        self.assertNotIn("private-file-id", json.dumps(archive))
        revision = archive["messages"][0]["versions"][0]["archive_version"]
        self.dm(f"/archive_file 33 {revision}")
        self.assertEqual(self.queue()[0][0], "sendMessage")
        self.dm(f"/archive_file 22 {revision}")
        self.assertEqual(self.queue()[0][0], "sendDocument")

    def test_csv_export_contains_versions_and_excludes_expired_or_revoked_content(self):
        self.grant(days=1)
        self.grant(chat=33, days=2)
        self.message(1, text="=1+1")
        self.message(1, kind="edited_business_message", edit_date=self.now + 1,
                     text='Привет; "мир"\nНовая строка')
        self.delete([1])
        self.message(2, text="hidden", has_protected_content=True)
        self.message(1, chat=33, text="other dialog")
        self.queue()
        self.dm("/archive_export_csv 22", owner=22)
        self.assertEqual(self.queue(), [])
        self.dm("/archive_export_csv 22")
        [(method, payload)] = self.queue()
        self.assertEqual(method, "sendDocument")
        field, suffix, raw = payload["_upload"]
        self.assertEqual((field, suffix), ("document", "csv"))
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
        rows = list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig")), delimiter=";"))
        self.assertEqual([row["Текст"] for row in rows], ["'=1+1", 'Привет; "мир"\nНовая строка', ""])
        self.assertTrue(rows[0]["Удаление зафиксировано (МСК)"])
        self.assertIn("недоступно", rows[2]["Статус"])
        self.dm("/archive_export_csv 22")
        self.dm("/archive_off 22")
        self.assertEqual([method for method, _ in self.queue()], ["sendMessage"])
        self.now += 2 * DAY
        self.dm("/archive_export_csv 33")
        [(method, payload)] = self.queue()
        self.assertEqual(method, "sendDocument")
        raw = payload["_upload"][2]
        self.assertEqual(len(raw.decode("utf-8-sig").splitlines()), 1)

    def test_memory_survives_restart_and_sends_due_reminder_once(self):
        from journal_memory import JournalMemory

        self.grant()
        self.store.memory = JournalMemory(self.store, self.archive, bot.format_time)
        self.dm("/memory_on 22")
        self.queue()
        phrase = "Напомни мне завтра в 18:00 отправить отчёт"
        self.message(1, text=phrase)
        self.message(2, author=11, text=phrase)
        self.message(2, author=11, text=phrase)
        [item] = self.store.memory.pending(11)
        self.assertTrue(bot.format_time(item["due"]).endswith("18:00:00"))
        self.assertEqual(len(self.queue()), 1)
        self.db.close()
        self.open()
        self.store.memory = JournalMemory(self.store, self.archive, bot.format_time)
        self.now = item["due"] - 2
        self.assertEqual(self.store.memory.step(self.now), 2)
        self.assertEqual(self.queue(), [])
        self.now += 2
        self.store.memory.step(self.now)
        self.store.memory.step(self.now)
        [(method, payload)] = self.queue()
        self.assertEqual((method, payload["chat_id"]), ("sendMessage", 11))
        self.assertIn("отправить отчёт", payload["text"])

    def test_memory_removes_pending_reminders_on_cancel_delete_and_revoke(self):
        from journal_memory import JournalMemory

        self.grant()
        self.store.memory = JournalMemory(self.store, self.archive, bot.format_time)
        self.dm("/memory_on 22")
        for mid in (1, 2, 3):
            self.message(mid, author=11, text=f"Напомни мне завтра в 18:00 задача {mid}")
        self.queue()
        first, second, third = self.store.memory.pending(11)
        self.dm("/forget_" + first["id"])
        self.delete([2])
        self.assertEqual(self.store.memory.pending(11), [third])
        self.message(5, text="/archive_revoke")
        self.assertEqual(self.store.memory.pending(11), [])
        self.assertIsNone(self.store.get("memory_enabled", 11, 22))
        self.now = second["due"]
        self.store.memory.step(self.now)
        self.assertNotIn("задача", repr(self.queue()))

    def test_memory_detects_commitments_and_confirmed_replies_in_scope(self):
        from journal_memory import JournalMemory

        self.grant()
        self.store.memory = JournalMemory(self.store, self.archive, bot.format_time)
        self.dm("/memory_on 22")
        self.queue()
        self.message(1, author=11, text="Завтра в 18:00 созвон с Кириллом")
        self.message(2, author=11, text="Через 30 минут скину отчёт")
        self.message(3, author=11, text="Созвонимся завтра в 18:00?")
        self.message(4, author=11, text="Завтра в 18:00 не смогу, созвон отменяем")
        self.message(5, author=11, text="Созвон завтра в 18:00 или 19:00")
        self.message(6, text="Завтра в 19:00 встреча")
        source = {"chat": {"id": 22, "type": "private"}, "from": {"id": 22},
                  "date": self.now, "message_id": 7, "text": "В пятницу в 18:00 встречаемся?"}
        self.message(8, author=11, text="Да, договорились", reply_to_message={**source, "has_protected_content": True})
        self.message(9, author=11, text="Да, договорились", reply_to_message={**source, "business_connection_id": "def"})
        self.message(10, author=11, text="Да, договорились", reply_to_message=source)
        self.message(11, author=11, text="Подтверждаю", reply_to_message=source)
        items = self.store.memory.pending(11)
        self.assertEqual([item["body"] for item in items],
                         ["созвон с Кириллом", "скину отчёт", "встречаемся"])
        self.assertEqual(items[1]["due"], self.now + 1800)
        notices = self.queue()
        self.assertEqual(len(notices), 3)  # STRICT keeps the peer proposal silent; the three scheduled tasks still notify.
        self.assertEqual(sum('подтверди' in payload.get('text', '') for _, payload in notices), 0)
        self.delete([7])
        self.assertEqual([item["source_mid"] for item in self.store.memory.pending(11)], [1, 2])

    def test_memory_context_limits_split_tasks_and_ambiguous_topics(self):
        from journal_memory import JournalMemory

        self.grant()
        self.grant(chat=33)
        self.store.memory = JournalMemory(self.store, self.archive, bot.format_time)
        self.dm("/memory_on 22")
        self.message(1, text="Завтра нужно отправить отчёт")
        self.message(2, text="В 18:00")
        self.message(3, chat=33, text="Отчёт послезавтра в 20:00")
        for mid in range(10, 225):
            self.message(mid, text="Отдельная реплика")
        self.now += 2 * 3600
        self.dm("/memory_context 22 5000 1")
        self.message(225, author=11, text="Договорились по отчёту")
        self.assertEqual(self.store.memory.pending(11), [])
        self.dm("/memory_context 22 10 72")
        self.message(226, author=11, text="Договорились по отчёту")
        self.assertEqual(self.store.memory.pending(11), [])
        self.dm("/memory_context 22 5000 720")
        self.message(227, author=11, text="Договорились по отчёту")
        [item] = self.store.memory.pending(11)
        self.assertEqual(item["body"], "нужно отправить отчёт")
        self.assertEqual((item["source_mid"], item["related_mid"]), (2, 1))
        self.delete([1])
        self.assertEqual(self.store.memory.pending(11), [])
        self.message(228, text="Презентация завтра в 15:00")
        self.message(229, text="Презентация завтра в 16:00")
        self.message(230, author=11, text="Договорились по презентации")
        self.assertEqual(self.store.memory.pending(11), [])
        self.message(231, text="Нужно подписать договор")
        self.message(232, text="Через 2 часа")
        self.message(233, author=11, text="Договорились")
        # A bare confirmation has multiple nearby candidates and is ignored.
        self.assertEqual(self.store.memory.pending(11), [])
        self.message(234, author=11, text="Подтверждаю по договору")
        [item] = self.store.memory.pending(11)
        self.assertEqual(item["due"], self.now + 7200)

    def test_protection_reply_metadata_timer_and_revoke(self):
        self.grant()
        self.message(5, text="ephemeral content", ephemeral_message_id=816,
                     photo=[{"file_id": "must-not-download"}])
        self.message(0, text="zero ID")
        self.message(6, caption="protected content", has_protected_content=True,
                     video_note={"file_id": "must-not-download"})
        self.message(7, text="reply", reply_to_message={
            "message_id": 5, "text": "reply must not persist this", "photo": [{"file_id": "nested"}]})
        self.message(9, message_auto_delete_timer_changed={"message_auto_delete_time": DAY})
        self.message(10, text="ordinary in timed chat")
        self.delete([5, 6, 10])
        stored, files = self.inspect_zip(self.export())
        records = json.dumps(stored)
        self.assertEqual(files, ["journal.json"])
        self.assertNotIn("must-not-download", records)
        self.assertNotIn("protected content", records)
        self.assertNotIn("reply must not persist this", records)
        self.assertIn('"reply_to_message_id": 5', records)
        self.assertIn("ordinary in timed chat", records)
        self.assertFalse(self.archive.step(lambda *_: self.fail("unexpected download")))
        self.dm("/archive_export 22")
        self.message(81, text="/archive_revoke")
        self.message(82, text="after revoke")
        self.assertEqual(len(self.queue()), 1)
        self.assertFalse(self.store.get("msg", 22, 82))
        self.assertFalse(self.inspect_zip(self.export())[0]["messages"])
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM ja_versions").fetchone()[0], 0)

    def test_expiry_and_owner_wipe_do_not_touch_other_chat(self):
        self.grant(days=1)
        self.grant(chat=33, days=2)
        self.message(1, text="expires first")
        self.message(1, chat=33, text="expires later")
        self.now += DAY + 1
        self.archive.cleanup(self.now)
        self.assertFalse(self.inspect_zip(self.export())[0]["messages"])
        self.assertTrue(self.inspect_zip(self.export(chat=33))[0]["messages"])
        self.dm("/archive_off 22")
        self.assertTrue(self.inspect_zip(self.export(chat=33))[0]["messages"])
        self.assertEqual(self.db.execute("PRAGMA integrity_check").fetchone()[0], "ok")

    def test_revoke_clears_scoped_cache_and_pending_legacy_notifications(self):
        self.db.execute("PRAGMA recursive_triggers=ON")
        self.legacy_message(1, text="target snapshot")
        self.legacy_message(1, chat=33, text="unrelated snapshot")
        sent = self.now
        self.now += 3
        self.legacy_message(1, kind="edited_business_message", date=sent, edit_date=self.now,
                     caption="target pending", photo=[{"file_id": "target-photo"}])
        self.legacy_message(1, chat=33, kind="edited_business_message", date=sent, edit_date=self.now,
                     text="unrelated pending")
        self.message(2, text="/archive_revoke")
        self.db.close()
        self.open()

        self.assertIsNone(self.store.get("msg", 22, 1))
        self.assertIsNone(self.db.execute("SELECT v FROM state WHERE k=?",
                                         (self.store.index(("msg", 22, 1)),)).fetchone())
        self.assertEqual(self.store.get("msg", 33, 1)["body"], "unrelated pending")
        self.delete([1], cid="def")
        pending = repr(self.queue())
        self.assertNotIn("target", pending)
        self.assertIn("unrelated pending", pending)

    def test_upgrade_drops_unscoped_queue_and_blocks_old_cache_on_revoke(self):
        # Simulate the legacy layout: the HMAC keys cannot be reversed to discover their chats.
        with self.db:
            self.db.execute("DELETE FROM state WHERE k=?", (self.store.index(("ja_queue_scope_v1",)),))
            self.store.put({"body": "old cached"}, "msg", 22, 77, expires_at=self.now + DAY)
            self.store.put({"body": "old unrelated"}, "msg", 33, 77, expires_at=self.now + DAY)
            self.store.say(11, "old unscoped pending")
        self.legacy_message(2, chat=33, text="old scoped")
        self.legacy_message(2, chat=33, kind="deleted_business_messages", message_ids=[2])
        self.db.close()
        self.open()
        carried = self.queue()
        self.assertEqual(len(carried), 1)
        self.assertIn("old scoped", carried[0][1]["text"])
        self.assertEqual(self.store.get("msg", 22, 77)["body"], "old cached")
        self.dm("/archive_off 22")
        self.assertIsNone(self.store.get("msg", 22, 77))
        self.assertEqual(self.store.get("msg", 33, 77)["body"], "old unrelated")
        self.grant()
        self.assertIsNone(self.store.get("msg", 22, 77))
        self.delete([77])
        self.assertNotIn("old cached", repr(self.queue()))

    def test_late_edit_after_retention_cannot_recreate_archive_after_restart(self):
        self.grant(days=1)
        self.message(1, text="first version")
        sent = self.now
        self.now += DAY
        self.message(1, kind="edited_business_message", date=sent, edit_date=self.now, text="too late")
        self.assertEqual(self.queue(), [])
        self.archive.cleanup(self.now)
        self.db.close()
        self.open()
        self.message(1, kind="edited_business_message", date=sent, edit_date=self.now, text="still too late")
        self.message(1, date=sent, text="old original delivered again")
        self.assertEqual(self.queue(), [])
        self.assertEqual(self.inspect_zip(self.export())[0]["messages"], [])
        self.message(2, kind="edited_business_message", date=self.now - 1, edit_date=self.now, text="recent edit")
        self.assertEqual(len(self.queue()), 1)

    def test_retry_survives_restart_and_other_dialog_progresses(self):
        self.grant()
        self.grant(chat=33)
        self.message(1, text="first")
        self.delete([1])
        self.message(2, photo=[{"file_id": "photo-id"}])
        self.delete([2])
        self.message(1, chat=33, text="other dialog")
        self.delete([1], chat=33)
        sent = []

        def fail_once(method, **payload):
            raise bot.ApiError(503, 10)

        self.assertTrue(self.store.deliver(fail_once))
        self.db.close()
        self.open()
        sent.extend(self.queue())
        self.assertEqual(len(sent), 1)
        self.assertIn("other dialog", sent[0][1]["text"])
        self.now += 60
        self.assertEqual([method for method, _ in self.queue()], ["sendMessage", "sendMessage", "sendPhoto"])

    def test_rate_limit_and_permanent_failure_leave_queue_working(self):
        for label in ("limited", "next"):
            with self.db:
                self.store.say(11, label)
        self.assertFalse(self.store.deliver(lambda *_args, **_kwargs: self.raise_api(429, 30)))
        self.db.close()
        self.open()
        self.assertEqual(self.queue(), [])
        self.now += 30
        self.assertTrue(self.store.deliver(lambda *_args, **_kwargs: self.raise_api(403, 0)))
        self.assertEqual([payload["text"] for _, payload in self.queue()], ["next"])

    def test_network_failure_has_a_bounded_retry_budget(self):
        with self.db:
            self.store.say(11, "retry budget")
        error = bot.telegram("MOCK")
        with patch.object(bot, "urlopen", side_effect=TimeoutError), patch("builtins.print") as logs:
            for _ in range(bot.MAX_SEND_ATTEMPTS):
                self.assertTrue(self.store.deliver(error))
                self.now += 300
        self.assertEqual(self.queue(), [])
        self.assertEqual(self.db.execute("SELECT count(*) FROM ja_delivery").fetchone()[0], 0)
        self.assertEqual(logs.call_args.args, ("delivery: failed code=503 attempt=5 category=timeout",))

    @staticmethod
    def raise_api(code, retry):
        raise bot.ApiError(code, retry)

    def test_download_work_survives_restart_and_result_after_revoke_is_discarded(self):
        self.grant()
        self.message(5, photo=[{"file_id": "restartable"}])
        self.db.close()
        self.open()
        seen = []
        def fetch(file_id, budget):
            seen.append(file_id)
            return b"ordinary", "jpg"
        self.assertTrue(self.archive.step(fetch))
        self.archive.future[1].result(timeout=2)
        self.assertEqual(seen, ["restartable"])
        self.message(55, text="/archive_revoke")
        self.assertFalse(self.archive.step(fetch))
        self.archive.close()
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM ja_versions").fetchone()[0], 0)

    def test_inspector_logs_field_presence_not_payload(self):
        logs = []
        inspector = EventInspector(22, emit=logs.append)
        inspector.command("/debug_on")
        inspector.observe(self.store, {"update_id": 1, "business_message": {
            "business_connection_id": "abc", "chat": {"type": "private", "id": 22},
            "ttl_seconds": 8, "ephemeral_message_id": 15, "text": "sensitive",
            "reply_to_message": {"message_id": 8, "video": {"file_id": "sensitive-file"}}}}, self.now)
        self.assertIn("ttl_seconds", logs[0])
        self.assertIn("ephemeral_message_id", logs[0])
        self.assertNotIn("sensitive", logs[0])

    def test_file_transport_never_uses_external_or_traversal_paths(self):
        for path in ("https://other.example/steal", "../file", "video/../file", "video/%2e%2e"):
            with patch.object(archive_media, "build_opener") as opener:
                with self.assertRaises(archive_media.MediaUnavailable):
                    archive_media.fetch_file(lambda *a, **kw: {"file_path": path}, "TEST_TOKEN", "F1", 20)
                opener.assert_not_called()
        with patch.object(archive_media, "build_opener") as opener:
            handle = opener.return_value.open.return_value
            handle.__enter__.return_value.read.return_value = b"test"
            data, suffix = archive_media.fetch_file(
                lambda *a, **kw: {"file_path": "video/file.mp4", "file_size": 4}, "TEST_TOKEN", "F1", 4
            )
            self.assertEqual((data, suffix), (b"test", "mp4"))
            self.assertEqual(opener.return_value.open.call_args.args[0],
                             "https://api.telegram.org/file/botTEST_TOKEN/video/file.mp4")
        payload, mime = archive_media.multipart({"chat_id": 11, "video": "fallback"},
                                                 ("video", "mp4", b"test"))
        self.assertIn(b'name="video"; filename="journal.mp4"', payload)
        self.assertIn(b"test", payload)
        self.assertNotIn(b"fallback", payload)
        self.assertTrue(mime.startswith("multipart/form-data; boundary="))
