import hashlib
import sqlite3
import unittest
from unittest.mock import patch

from cryptography.fernet import Fernet

import bot_22_experimental as bot
from dialog_archive import DialogArchive
from reply_media_probe import MAX_BYTES, RESULT_SECONDS, WINDOW_SECONDS, ReplyMediaProbe

OWNER = 11
TEST_CHAT = 22
CID = "test-connection"
SAMPLE = b"OWN-TEST-CONTROL-FILE-f345d"


class ProbeTest(unittest.TestCase):
    def setUp(self):
        self.now = 1800000000
        clock = patch("time.time", side_effect=lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.store = bot.Store(self.db, Fernet.generate_key())
        self.archive = DialogArchive(self.store, bot.MEDIA, bot.notification, bot.format_time)
        with self.db:
            self.store.put(OWNER, "owner")
            self.store.put(True, "conn", CID)
        self.fetched = []
        self.fetch_result = (SAMPLE, "jpg")
        self.probe = ReplyMediaProbe(self.store, TEST_CHAT, self.fetch)
        self.store.probe = self.probe
        self.addCleanup(self.probe.close)

    def fetch(self, file_id, limit):
        self.fetched.append((file_id, limit))
        return self.fetch_result

    def event(self, update):
        with self.db:
            bot.handle(self.store, update, "", lambda *a, **kw: self.fail("unexpected API"), received_at=self.now)

    def command(self, text, sender=OWNER):
        self.event({"message": {"chat": {"type": "private", "id": sender}, "from": {"id": sender}, "text": text}})

    def incoming(self, *, sender=TEST_CHAT, chat=TEST_CHAT, kind="business_message", **extra):
        message = {
            "chat": {"id": chat, "type": "private"}, "business_connection_id": CID,
            "message_id": 100, "date": self.now, "from": {"id": sender}, **extra,
        }
        self.event({kind: message})

    def arm(self, confirm=True):
        self.command("/probe_arm " + hashlib.sha256(SAMPLE).hexdigest())
        session = self.store.get("probe_session")
        self.assertEqual(session["status"], "ожидание согласия")
        if confirm:
            self.incoming(text="/probe_consent " + session["code"])
        return session

    def reply(self, **fields):
        original = {
            "chat": {"id": TEST_CHAT, "type": "private"}, "from": {"id": TEST_CHAT},
            "business_connection_id": CID, "message_id": 1, "date": self.now,
            "has_protected_content": True, "photo": [{"file_id": "own-file"}], **fields,
        }
        self.incoming(sender=OWNER, text="test reply", reply_to_message=original)

    def complete(self):
        self.assertTrue(self.probe.step())
        self.probe.future[1].result(timeout=3)
        self.assertFalse(self.probe.step())

    def drain(self):
        sent = []
        while self.store.deliver(lambda method, **data: sent.append((method, data))):
            pass
        return sent

    def test_disabled_and_nonowner_cannot_arm(self):
        self.reply()
        self.assertFalse(self.probe.step())
        self.command("/probe_arm " + "a" * 64, sender=TEST_CHAT)
        self.assertIsNone(self.store.get("probe_session"))
        self.probe.enabled = False
        self.command("/probe_arm " + "a" * 64)
        self.assertIsNone(self.store.get("probe_session"))
        self.assertEqual(self.fetched, [])

    def test_only_configured_chat_is_eligible(self):
        probe = ReplyMediaProbe(self.store, None, self.fetch)
        self.addCleanup(probe.close)
        self.assertFalse(probe.enabled)
        for value in ("", "a", "g" * 64, "a" * 65):
            self.command("/probe_arm " + value)
            self.assertIsNone(self.store.get("probe_session"))

    def test_peer_consent_is_required_and_cannot_be_replayed(self):
        session = self.arm(confirm=False)
        self.reply()
        self.assertFalse(self.probe.step())
        self.incoming(sender=OWNER, text="/probe_consent " + session["code"])
        self.incoming(sender=33, chat=33, text="/probe_consent " + session["code"])
        self.incoming(text="/probe_consent невалидно")
        self.assertEqual(self.store.get("probe_session")["status"], "ожидание согласия")
        self.incoming(text="/probe_consent " + session["code"])
        self.reply()
        self.incoming(text="/probe_consent " + session["code"])
        self.assertEqual(self.store.get("probe_session")["status"], "попытка")
        self.complete()
        self.incoming(text="/probe_consent " + session["code"])
        self.assertFalse(self.probe.step())
        self.assertEqual(len(self.fetched), 1)

    def test_exact_known_file_is_encrypted_and_export_is_owner_only(self):
        self.arm()
        self.reply()
        self.reply()
        self.complete()
        self.assertEqual(self.fetched, [("own-file", MAX_BYTES)])
        result = self.store.get("probe_result")
        self.assertEqual(self.probe.upload(result["session"])[2], SAMPLE)
        blobs = [row[0] for row in self.db.execute("SELECT v FROM state")]
        self.assertTrue(all(SAMPLE not in blob and b"own-file" not in blob for blob in blobs))
        self.assertIsNone(self.store.get("probe_pending"))
        self.drain()
        self.command("/probe_export", sender=TEST_CHAT)
        self.assertEqual(self.drain(), [])
        self.command("/probe_export")
        sent = self.drain()
        self.assertEqual(sent[0], ("sendDocument", {"chat_id": OWNER, "_upload": ("document", "jpg", SAMPLE)}))
        self.assertIsNone(self.probe.upload("different-session"))

    def test_reply_scope_and_original_sender_and_age_are_checked(self):
        self.arm()
        for fields in (
            {"from": {"id": 33}}, {"from": {"id": TEST_CHAT, "is_bot": True}},
            {"chat": {"id": 33}}, {"date": self.now - 1}, {"date": self.now + 1},
            {"business_connection_id": "other"}, {"message_id": 0},
            {"paid_media": {}}, {"photo": [{"file_id": ""}]},
            {"has_protected_content": False},
        ):
            self.reply(**fields)
            self.assertFalse(self.probe.step(), fields)
        self.assertEqual(self.fetched, [])
        self.assertIsNone(self.store.get("probe_result"))

    def test_mismatch_and_oversize_are_discarded(self):
        for data in (b"other bytes", b"", b"x" * (MAX_BYTES + 1)):
            with self.subTest(size=len(data)):
                self.arm()
                self.reply()
                self.fetch_result = (data, "jpg")
                self.complete()
                self.assertIsNone(self.store.get("probe_result"))
                self.assertIsNone(self.store.get("probe_pending"))

    def test_request_error_reports_code_without_secret_and_does_not_retry(self):
        self.arm()
        self.reply()
        self.probe.fetch = lambda *_: self.fail_api()
        self.assertTrue(self.probe.step())
        self.probe.future[1].exception(timeout=3)
        self.assertFalse(self.probe.step())
        text = repr(self.drain())
        self.assertIn("API 403", text)
        self.assertNotIn("NEVER-LOG-THIS", text)
        self.assertIsNone(self.store.get("probe_result"))
        self.assertFalse(self.probe.step())

    @staticmethod
    def fail_api():
        error = bot.ApiError(403)
        error.args = ("NEVER-LOG-THIS",)
        raise error

    def test_stop_revoke_disconnect_and_expiry_discard_inflight_result(self):
        for action in ("off", "revoke", "disconnect", "expiry"):
            with self.subTest(action=action):
                self.store.put(True, "conn", CID)
                self.store.forget("ja_policy", OWNER, TEST_CHAT)
                self.arm()
                self.reply()
                self.assertTrue(self.probe.step())
                self.probe.future[1].result(timeout=3)
                if action == "off":
                    self.command("/probe_off")
                elif action == "revoke":
                    self.incoming(text="/archive_revoke")
                elif action == "disconnect":
                    self.store.put(False, "conn", CID)
                else:
                    self.now += WINDOW_SECONDS
                self.assertFalse(self.probe.step())
                self.assertIsNone(self.store.get("probe_result"))

    def test_export_expires_and_restart_clears_result(self):
        self.arm()
        self.reply()
        self.complete()
        self.drain()
        self.command("/probe_export")
        self.now += RESULT_SECONDS
        self.assertEqual(self.drain(), [])
        self.probe.step()
        self.assertIsNone(self.db.execute("SELECT v FROM state WHERE k=?",
                                         (self.store.index(("probe_result",)),)).fetchone())
        self.arm()
        self.reply()
        self.complete()
        restarted = ReplyMediaProbe(self.store, TEST_CHAT, self.fetch)
        self.addCleanup(restarted.close)
        self.assertIsNone(self.store.get("probe_result"))
        self.assertIsNone(self.store.get("probe_session"))

    def test_stage01_archive_remains_silent_and_idempotent(self):
        self.command("/archive_offer " + str(TEST_CHAT) + " 7")
        code = self.store.get("ja_offer", OWNER, TEST_CHAT)["code"]
        self.incoming(text="/archive_consent " + code)
        self.now += 1
        self.arm()
        self.incoming(text="ordinary test message")
        self.drain()
        self.incoming(kind="edited_business_message", edit_date=self.now, text="edited test message")
        sent = self.drain()
        self.assertEqual(len(sent), 1)
        self.assertIn("Сообщение изменено", sent[0][1]["text"])
        self.assertFalse(self.probe.step())


if __name__ == "__main__":
    unittest.main()
