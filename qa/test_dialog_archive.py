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

    def test_delayed_consent_boundary_records_first_message_once_across_restart(self):
        code = self.offer()
        consent_at = self.now - 60
        first_msg_at = self.now - 59
        self.message(10, date=consent_at, text="/archive_consent " + code)
        self.queue()
        self.message(11, date=first_msg_at, text="first delayed message")
        # Replay must not create a second version.
        self.message(11, date=first_msg_at, text="first delayed message")
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM ja_versions").fetchone()[0], 1)
        data, _ = self.inspect_zip(self.export())
        versions = [v for item in data["messages"] for v in item["versions"]]
        self.assertEqual([v["message_text"] for v in versions], ["first delayed message"])
        self.db.close()
        self.open()
        self.message(11, date=first_msg_at, text="first delayed message")
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM ja_versions").fetchone()[0], 1)
        data, _ = self.inspect_zip(self.export())
        versions = [v for item in data["messages"] for v in item["versions"]]
        self.assertEqual([v["message_text"] for v in versions], ["first delayed message"])

    def test_same_second_edit_before_consent_excluded_no_media_no_notice(self):
        code = self.offer()
        same_sec = self.now
        self.message(999, date=same_sec, text="/archive_consent " + code)
        self.queue()
        self.message(
            998,
            kind="edited_business_message",
            date=same_sec,
            edit_date=same_sec + 5,
            caption="edited pre-consent",
            photo=[{"file_id": "pre-consent-photo"}],
        )
        self.message(1000, date=same_sec, text="allowed same second")
        self.assertEqual(self.queue(), [])
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM ja_versions").fetchone()[0], 1)
        data, names = self.inspect_zip(self.export())
        self.assertEqual(names, ["journal.json"])
        versions = [v for item in data["messages"] for v in item["versions"]]
        self.assertEqual([item["message_id"] for item in data["messages"]], [1000])
        self.assertEqual([v["message_text"] for v in versions], ["allowed same second"])
        self.db.close()
        self.open()
        data, _ = self.inspect_zip(self.export())
        self.assertEqual([item["message_id"] for item in data["messages"]], [1000])

    def test_invalid_consent_date_or_id_rejected_and_legacy_same_second_excluded(self):
        code = self.offer()
        # Missing / invalid date or message_id must not activate policy or consume offer.
        for bad_fields in ({"date": 0}, {"date": "bad"}, {"date": None}, {"message_id": 0}):
            payload = {
                "business_connection_id": "abc",
                "chat": {"type": "private", "id": 22},
                "from": {"id": 22},
                "message_id": bad_fields.get("message_id", 10),
                "date": bad_fields.get("date", self.now),
                "text": "/archive_consent " + code,
            }
            if bad_fields.get("date") is None and "date" in bad_fields:
                del payload["date"]
            self.event({"business_message": payload})
            self.assertEqual(self.archive.policy(11, 22), {})
            self.assertIsNotNone(self.store.get("ja_offer", 11, 22))
        # Expired code, wrong author, and revoke checks still work.
        self.now += DAY + 1
        self.message(10, text="/archive_consent " + code)
        self.assertEqual(self.archive.policy(11, 22), {})

        # Legacy policy without since_message_id must NOT include same-second messages retroactively.
        same_sec = self.now
        with self.db:
            self.store.put({"mode": "active", "cid": "abc", "since": same_sec, "days": 7}, "ja_policy", 11, 22)
        self.message(1, date=same_sec, text="ambiguous legacy same second")
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM ja_versions").fetchone()[0], 0)
        self.dm("/archive_status 22")
        status_text = "\n".join(p.get("text", "") for _, p in self.queue())
        self.assertIn("ambiguous_same_second", status_text)
        self.message(2, date=same_sec + 1, text="strictly after legacy since")
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM ja_versions").fetchone()[0], 1)

        # Re-consent must NOT extend existing message retain_until.
        existing_deadline = self.db.execute("SELECT retain_until FROM ja_messages WHERE id=1").fetchone()[0]
        self.now += 10
        new_code = self.offer(days=30)
        self.message(3, date=self.now, text="/archive_consent " + new_code)
        self.queue()
        self.message(2, kind="edited_business_message", date=same_sec + 1, edit_date=self.now + 5, text="edited keep ttl")
        self.assertEqual(self.db.execute("SELECT retain_until FROM ja_messages WHERE id=1").fetchone()[0], existing_deadline)

        # Cross-connection same-second message after verified migration cannot rely on ID ordering.
        with self.db:
            self.store.put({"mode": "active", "cid": "abc", "since": self.now, "since_message_id": 500, "since_cid": "abc", "days": 7},
                           "ja_policy", 11, 33)
        self.event({"business_connection": {"id": "def", "user": {"id": 11}, "is_enabled": True}})
        self.message(501, chat=33, cid="def", date=self.now, text="cross connection same second")
        self.assertEqual(
            self.db.execute("SELECT COUNT(*) FROM ja_versions v JOIN ja_messages m ON m.id=v.msg WHERE m.scope=?",
                            (self.archive.scope(11, 33),)).fetchone()[0],
            0,
        )

    def _status(self, chat):
        self.dm(f"/archive_status {chat}")
        return "\n".join(p.get("text", "") for _, p in self.queue())

    def test_connection_change_status_pause_archive_access_and_reconsent_recovery(self):
        # Chat 44 has no policy; chat 33 has only legacy notification cache.
        no_policy_status = self._status(44)
        self.assertIn("не настроен", no_policy_status)
        with self.db:
            self.store.put_legacy_snapshot({"sender": "Peer", "body": "cached"}, 11, 33, 1, self.now + DAY)
        legacy_status = self._status(33)
        self.assertIn("Кэш уведомлений: активен по старым правилам", legacy_status)
        self.assertNotEqual(no_policy_status, legacy_status)

        self.grant(chat=22, cid="abc")
        self.message(1, chat=22, cid="abc", text="before switch")
        # Event from another allowed connection def without verified jn_connection snapshot.
        self.message(2, chat=22, cid="def", text="during unverified switch")
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM ja_versions").fetchone()[0], 1)
        paused_status = self._status(22)
        self.assertIn("Запись приостановлена", paused_status)
        self.assertIn("Прежний архив доступен", paused_status)

        # Previous archive remains exportable while paused.
        self.dm("/archive_export 22")
        method, upload = self.queue()[0]
        self.assertEqual(method, "sendDocument")
        data, _ = self.inspect_zip(upload["_upload"][2])
        self.assertEqual([v["message_text"] for m in data["messages"] for v in m["versions"]], ["before switch"])

        # Grant new consent on def and verify first message enters export + stale abc event does not reset def.
        self.grant(chat=22, cid="def")
        self.message(3, chat=22, cid="def", text="after new consent on def")
        self.assertIn("Запись: активна", self._status(22))
        self.message(4, chat=22, cid="abc", date=self.now - 100, text="stale abc event")
        self.assertEqual(self.archive.policy(11, 22)["cid"], "def")
        self.assertIn("Запись: активна", self._status(22))
        data, _ = self.inspect_zip(self.export(chat=22))
        texts = [v["message_text"] for m in data["messages"] for v in m["versions"]]
        self.assertEqual(texts, ["before switch", "after new consent on def"])

        # Revoke during a pause and check distinct revoked status + inaccessible export.
        self.message(5, chat=22, cid="abc", date=self.now, text="trigger pause before revoke")
        self.assertIn("Запись приостановлена", self._status(22))
        self.message(6, chat=22, cid="def", text="/archive_revoke")
        self.queue()
        revoked_status = self._status(22)
        self.assertIn("отозван и выключен", revoked_status)
        self.assertIn("заблокирован после отзыва", revoked_status)
        self.assertNotEqual(revoked_status, no_policy_status)
        self.dm("/archive_export 22")
        self.assertEqual(self.queue()[0][0], "sendMessage")

    def test_disconnect_unknown_connection_and_second_dialog_independence(self):
        self.grant(chat=22, cid="abc")
        self.grant(chat=33, cid="abc")
        self.event({"business_connection": {"id": "abc", "user": {"id": 11}, "is_enabled": False}})
        # Even without new messages, status immediately shows disconnect and next step.
        disconnected_status = self._status(22)
        self.assertIn("Подключение Telegram недоступно", disconnected_status)
        self.assertIn("Запись приостановлена", disconnected_status)
        self.assertIn("/connect", disconnected_status)
        self.db.close()
        self.open()
        self.assertIn("Запись приостановлена", self._status(22))

        # Re-enabling same connection resumes recording.
        self.event({"business_connection": {"id": "abc", "user": {"id": 11}, "is_enabled": True}})
        self.assertIn("Запись: активна", self._status(22))

        # Unknown connection state is explicitly reported.
        with self.db:
            self.store.put({"mode": "active", "cid": "never_seen", "since": self.now, "days": 7}, "ja_policy", 11, 55)
        unknown_status = self._status(55)
        self.assertIn("Состояние подключения неизвестно", unknown_status)
        self.assertIn("Запись приостановлена", unknown_status)

        # Revoking chat 22 keeps chat 33 independent and active.
        self.dm("/archive_off 22")
        self.queue()
        self.assertIn("отозван и выключен", self._status(22))
        self.assertIn("Запись: активна", self._status(33))
        self.message(1, chat=33, cid="abc", text="second dialog stays active")
        data, _ = self.inspect_zip(self.export(chat=33))
        self.assertEqual([v["message_text"] for m in data["messages"] for v in m["versions"]],
                         ["second dialog stays active"])

    def test_version_limit_skips_duplicates_deletes_warnings_and_restart(self):
        import dialog_archive
        self.grant(chat=22, cid="abc")
        with patch.object(dialog_archive, "MAX_VERSIONS", 2):
            self.message(1, text="first version secret")
            self.assertEqual(self.queue(), [])
            # Last available slot fills 2/2 and warns at >=90% once.
            self.message(2, text="second version secret")
            warn_msgs = [p["text"] for _, p in self.queue()]
            self.assertEqual(len(warn_msgs), 1)
            self.assertIn("90%", warn_msgs[0])

            # Exceeding limit skips and warns once; message text never enters skip metadata.
            self.message(3, text="SENSITIVE_OVERFLOW_TEXT")
            refuse_msgs = [p["text"] for _, p in self.queue()]
            self.assertEqual(len(refuse_msgs), 1)
            self.assertIn("достигнут лимит версий", refuse_msgs[0])
            self.assertIn("автоматически не восстанавливаются", refuse_msgs[0])

            # Duplicate replay of existing version does NOT increment skip counter.
            self.message(2, text="second version secret")
            self.assertEqual(self.queue(), [])
            self.assertEqual(self.archive._limit_state()["total_skips"], 1)

            # Restart and exceed again: skip counter grows, no duplicate refusal stream.
            self.db.close()
            self.open()
            self.message(4, text="ANOTHER_OVERFLOW_TEXT")
            self.assertEqual(self.queue(), [])
            state = self.archive._limit_state()
            self.assertEqual(state["total_skips"], 2)
            self.assertEqual(state["by_reason"], {"version_limit": 2})
            raw_blob = repr(state) + repr(self.store.get("ja_dialog_skips", 11, 22))
            self.assertNotIn("SENSITIVE_OVERFLOW_TEXT", raw_blob)
            self.assertNotIn("ANOTHER_OVERFLOW_TEXT", raw_blob)

            # Known delete and unknown delete (no ja_versions row needed) still succeed.
            self.delete([1, 99])
            self.assertEqual(len(self.queue()), 2)
            self.assertEqual(self.archive._limit_state()["total_skips"], 2)

    def test_message_limit_cross_chat_edits_deletes_and_expiry_recovery(self):
        import dialog_archive
        self.grant(chat=22, cid="abc", days=1)
        self.grant(chat=33, cid="abc", days=5)
        with patch.object(dialog_archive, "MAX_MESSAGES", 2):
            self.message(1, chat=22, text="chat22 msg1")
            self.message(2, chat=22, text="chat22 msg2")
            self.queue()

            # Chat 33 hits message_limit while chat 22 data stays intact.
            self.message(10, chat=33, text="chat33 blocked")
            refuse_msgs = [p["text"] for _, p in self.queue()]
            self.assertEqual(len(refuse_msgs), 1)
            self.assertIn("достигнут лимит записей", refuse_msgs[0])
            self.assertEqual(self.archive._limit_state()["by_reason"], {"message_limit": 1})

            # Duplicate replay of chat 22 msg1 does NOT add a skip.
            self.message(1, chat=22, text="chat22 msg1")
            self.assertEqual(self.archive._limit_state()["total_skips"], 1)

            # Edit and known-delete on existing chat 22 messages still succeed (no new ja_messages row).
            self.message(1, chat=22, kind="edited_business_message", date=self.now, edit_date=self.now + 1, text="chat22 edited")
            self.assertEqual(len(self.queue()), 1)
            self.delete([2], chat=22)
            self.assertEqual(len(self.queue()), 1)

            # Unknown delete on chat 33 hits message_limit_delete without repeating refusal notice.
            self.delete([999], chat=33)
            self.assertEqual(self.queue(), [])
            self.assertEqual(self.archive._limit_state()["by_reason"], {"message_limit": 1, "message_limit_delete": 1})

            # Advance past chat 22's 1-day retention; chat 33 write triggers proactive expiry cleanup and recovery.
            self.now += DAY + 10
            self.message(11, chat=33, text="chat33 after expiry")
            recovery_msgs = [p["text"] for _, p in self.queue()]
            self.assertTrue(any("запись возобновлена" in text for text in recovery_msgs))
            self.assertTrue(any("автоматически не восстанавливаются" in text for text in recovery_msgs))
            data, _ = self.inspect_zip(self.export(chat=33))
            self.assertEqual([v["message_text"] for m in data["messages"] for v in m["versions"]],
                             ["chat33 after expiry"])
            status = self._status(33)
            self.assertIn("Пропуски по диалогу: 2", status)
            self.assertIn("Запись возобновлена", status)

        # Revoking chat 33 clears its dialog skips without affecting global/other state.
        self.dm("/archive_off 33")
        self.queue()
        self.assertIsNone(self.store.get("ja_dialog_skips", 11, 33))

    def test_media_quota_exhaustion_does_not_block_or_count_as_text_limit(self):
        import dialog_archive
        self.grant(chat=22, cid="abc")
        with patch.object(dialog_archive, "MAX_MEDIA", 1):
            self.message(1, photo=[{"file_id": "big_photo", "file_size": 100}])
            self.archive.step(lambda *_: (b"x" * 100, "jpg"))
            self.archive.close()
            self.assertEqual(self.archive.version(1)["content_availability"], "quota")
            self.message(2, text="plain text still archives")
            self.assertEqual(self.archive.version(2)["message_text"], "plain text still archives")
            self.assertEqual(self.archive._limit_state(), {})

    def test_accounts_process_sqlite_error_rolls_back_archive_and_cursor(self):
        from journal_accounts import Account, Accounts
        self.grant(chat=22, cid="abc")
        accounts = Accounts(self.store, Account(self.store), lambda *_: None, bot.handle, bot.ApiError, bot.UPDATES[2:])
        with self.db:
            key = self.store.index(("business_route", "abc"))
            self.db.execute("INSERT OR IGNORE INTO journal_connections VALUES (?,?)", (key, 11))
            self.store.put([501, self.now], "cursor")

        update = {
            "update_id": 501,
            "business_message": {
                "business_connection_id": "abc",
                "chat": {"type": "private", "id": 22},
                "from": {"id": 22},
                "message_id": 77,
                "date": self.now,
                "text": "atomic rollback check",
            },
        }
        with patch.object(self.archive, "capture", side_effect=sqlite3.OperationalError("simulated failure")):
            accounts.handle = bot.handle
            with self.assertRaises(sqlite3.OperationalError):
                accounts.process(update, None, self.now)

        # Both cursor and archive state must be rolled back.
        self.assertEqual(self.store.get("cursor"), [501, self.now])
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM ja_versions").fetchone()[0], 0)

        # Reopen and replay succeeds cleanly and advances cursor to 502.
        self.db.close()
        self.open()
        accounts = Accounts(self.store, Account(self.store), lambda *_: None, bot.handle, bot.ApiError, bot.UPDATES[2:])
        accounts.process(update, None, self.now)
        self.assertEqual(self.store.get("cursor"), [502, self.now])
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM ja_versions").fetchone()[0], 1)
