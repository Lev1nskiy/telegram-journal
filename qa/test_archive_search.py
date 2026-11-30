import re
import sqlite3
import unittest
from unittest.mock import patch

from cryptography.fernet import Fernet

import bot_22_experimental as bot
from archive_search import ArchiveSearch, SESSION_SECONDS


class SearchTest(unittest.TestCase):
    def setUp(self):
        self.now = 1800000000
        clock = patch("time.time", side_effect=lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.store = bot.Store(self.db, Fernet.generate_key())
        self.archive = bot.DialogArchive(self.store, bot.MEDIA, bot.notification, bot.format_time)
        self.store.search = ArchiveSearch(self.store, bot.notification, bot.format_time)
        with self.db:
            self.store.put(11, "owner")
            self.store.put(True, "conn", "mock")
        self.grant(22)

    def message(self, mid, chat=22, kind="business_message", **fields):
        payload = {"business_connection_id": "mock", "chat": {"type": "private", "id": chat},
                   "from": {"id": chat, "first_name": "Тест", "username": "demo"},
                   "message_id": mid, "date": self.now, **fields}
        with self.db:
            bot.handle(self.store, {kind: payload}, "", None, received_at=self.now)

    def command(self, text, sender=11, private=True):
        with self.db:
            bot.handle(self.store, {"message": {"chat": {"type": "private" if private else "group", "id": sender},
                                               "from": {"id": sender}, "text": text}}, "", None)

    def grant(self, chat):
        self.command(f"/archive_offer {chat} 7")
        code = self.store.get("ja_offer", 11, chat)["code"]
        self.message(9999, chat=chat, text="/archive_consent " + code)
        self.now += 1  # Subsequent fixture messages belong to a later Telegram second.
        self.drain()

    def drain(self):
        result = []
        while self.store.deliver(lambda method, **data: result.append(data.get("text", ""))):
            pass
        return result

    def test_owner_only_and_scoped_search_do_not_expose_another_chat(self):
        self.grant(33)
        self.message(1, text="find first chat")
        self.message(1, chat=33, text="find second chat")
        self.command("/search find", sender=22)
        self.command("/search find", private=False)
        self.assertEqual(self.drain(), [])
        self.command("/search 22 find")
        result = "\n".join(self.drain())
        self.assertIn("first chat", result)
        self.assertNotIn("second chat", result)
        self.command("/search 44 find")
        self.assertNotIn("second chat", "\n".join(self.drain()))

    def test_deleted_previous_versions_captions_and_cyrillic_are_searchable(self):
        self.message(1, text="Ёлка <секрет>")
        self.message(1, kind="edited_business_message", text="changed content", edit_date=self.now + 1)
        self.message(1, kind="deleted_business_messages", message_ids=[1])
        self.message(2, caption="ЕЛКА на фотографии", photo=[{"file_id": "synthetic-photo"}])
        self.message(3, text="ёлка protected", has_protected_content=True)
        self.command("/archive_off 44")  # A genuine previous denial must remain blocked.
        self.message(1, chat=44, text="ёлка without consent")
        self.drain()
        self.command("/search елка")
        result = "\n".join(self.drain())
        self.assertIn("Ёлка &lt;секрет&gt;", result)
        self.assertIn("предыдущая версия", result)
        self.assertIn("удалённое сообщение", result)
        self.assertIn("ЕЛКА на фотографии", result)
        self.assertNotIn("protected", result)
        self.assertNotIn("without consent", result)
        self.assertIn("@demo", result)

    def test_pagination_deduplicates_message_versions_and_can_be_stopped(self):
        for mid in range(1, 8):
            self.message(mid, text=f"needle message {mid}")
            self.message(mid, kind="edited_business_message", text=f"needle revision {mid}", edit_date=self.now + 1)
        self.drain()
        all_cards = []
        for command in ("/search needle", "/search_next", "/search_next"):
            self.command(command)
            cards = [text for text in self.drain() if "🔎 Найдено" in text]
            all_cards.extend(cards)
        ids = [int(re.search(r"№([0-9]+)", card)[1]) for card in all_cards]
        self.assertEqual(ids, [7, 6, 5, 4, 3, 2, 1])
        self.command("/search needle")
        self.assertIsNotNone(self.store.get("ja_search", 11))
        self.command("/search_stop")
        self.assertIsNone(self.store.get("ja_search", 11))

    def test_revoke_expiry_and_owner_scope_are_rechecked(self):
        for mid in range(1, 5):
            self.message(mid, text="private-search-marker")
        self.command("/search private-search-marker")
        raw = b"".join(row[0] for row in self.db.execute("SELECT v FROM state"))
        self.assertNotIn(b"private-search-marker", raw)
        self.command("/archive_off 22")
        self.assertIsNone(self.store.get("ja_search", 11))
        self.assertNotIn("private-search-marker", "\n".join(self.drain()))
        self.grant(22)
        for mid in range(10, 14):
            self.message(mid, text="new-marker")
        self.command("/search new-marker")
        self.drain()
        self.now += SESSION_SECONDS
        self.command("/search_next")
        self.assertIn("Активного поиска нет", "\n".join(self.drain()))
        self.now += 7 * 86400
        self.command("/search new-marker")
        self.assertNotIn("new-marker", "\n".join(self.drain()))

    def test_file_browser_filters_stored_media_and_one_tap_download_is_scoped(self):
        self.message(1, caption="own photo", photo=[{"file_id": "photo"}])
        self.message(2, caption="own document", document={"file_id": "document"})
        self.message(3, caption="still pending", photo=[{"file_id": "pending"}])
        rows = self.db.execute("SELECT id FROM ja_versions ORDER BY id").fetchall()

        class Completed:
            def result(self):
                return b"SYNTHETIC_MEDIA", "bin"

        for row in rows[:2]:
            self.archive.finish_fetch(row[0], Completed(), self.now)
        self.command("/files фото")
        result = "\n".join(self.drain())
        self.assertIn("own photo", result)
        self.assertNotIn("own document", result)
        self.assertNotIn("still pending", result)
        command = re.search(r"/file_[0-9]+", result)[0]
        self.command(command, sender=22)
        self.assertEqual(self.drain(), [])
        self.command(command)
        sent = []
        while self.store.deliver(lambda method, **data: sent.append((method, data))):
            pass
        self.assertEqual(sent[0][0], "sendDocument")
        self.assertEqual(sent[0][1]["_upload"][2], b"SYNTHETIC_MEDIA")
        self.assertEqual(sent[0][1]["chat_id"], 11)
        self.command("/archive_off 22")
        self.drain()
        self.command(command)
        self.assertIn("недоступна", "\n".join(self.drain()))


if __name__ == "__main__":
    unittest.main()
