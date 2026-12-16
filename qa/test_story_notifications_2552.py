"""Story Insights QA 2.5.5.2: компактные уведомления, локальное время и отзыв."""
from datetime import datetime, timezone
from pathlib import Path
import tempfile
import time
import unittest
from types import SimpleNamespace as NS
from zoneinfo import ZoneInfo

from story_bridge import Vault
from story_service import compare, notice, queue
from tools.story_insights import Viewer


class MemoryDB:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class QueueStore:
    def __init__(self, owner=11, zone="Europe/Moscow"):
        self.owner = owner
        self.zone = zone
        self.sent = []
        self.says = []
        self.values = {}
        self.memory = NS(zone=lambda _owner: self.zone)
        self.db = MemoryDB()

    def get(self, *key):
        if key == ("owner",):
            return self.owner
        return self.values.get(key)

    def put(self, value, *key, **kwargs):
        self.values[key] = value

    def send(self, method, **payload):
        self.sent.append((method, payload))

    def say(self, owner, body):
        self.says.append(body)


class StoryNotifications2552(unittest.TestCase):
    def test_story_11_12_13_14_15_16_compact_format(self):
        viewed = int(datetime(2026, 12, 16, 10, 59, tzinfo=timezone.utc).timestamp())
        detected = int(datetime(2026, 12, 16, 11, 0, tzinfo=timezone.utc).timestamp())
        text = notice(72, [1378465080, "Ксения", "kk_sEnyAA", viewed], detected, "Europe/Moscow")
        lines = text.splitlines()
        self.assertEqual(lines[0], "История №72 · Просмотр исчез")
        self.assertIn("Ксения", text)
        self.assertIn('<a href="https://t.me/kk_sEnyAA">@kk_sEnyAA</a> · ID 1378465080', text)
        self.assertIn("Просмотр: 13:59", text)
        self.assertIn("Обнаружено: 14:00", text)
        self.assertNotIn("двух полных списках", text)
        self.assertNotIn("Причина неизвестна", text)
        self.assertNotIn("UTC", text)
        self.assertNotIn("https://t.me/kk_sEnyAA\n", text)

    def test_story_17_user_timezone_and_cross_day(self):
        same_day_view = int(datetime(2026, 12, 16, 10, 59, tzinfo=timezone.utc).timestamp())
        same_day_detect = int(datetime(2026, 12, 16, 11, 0, tzinfo=timezone.utc).timestamp())
        yekat = notice(1, [2, "Имя", "", same_day_view], same_day_detect, "Asia/Yekaterinburg")
        self.assertIn("Просмотр: 15:59", yekat)
        self.assertIn("Обнаружено: 16:00", yekat)
        cross_view = int(datetime(2026, 12, 15, 23, 58, tzinfo=ZoneInfo("Europe/Moscow")).timestamp())
        cross_detect = int(datetime(2026, 12, 16, 0, 1, tzinfo=ZoneInfo("Europe/Moscow")).timestamp())
        cross = notice(1, [2, "Имя", "", cross_view], cross_detect, "Europe/Moscow")
        self.assertIn("Просмотр: 15.12.2026, 23:58", cross)
        self.assertIn("Обнаружено: 16.12.2026, 00:01", cross)

    def test_story_no_username_and_no_view_time_and_no_empty_fields(self):
        now = int(time.time())
        text = notice(5, [42, "Имя\n", "", 0], now, "Europe/Moscow")
        self.assertIn("ID 42", text)
        self.assertNotIn("@", text)
        self.assertNotIn("время недоступно\nОбнаружено: время", text)
        self.assertIn("Просмотр: время недоступно", text)
        self.assertNotIn("None", text)
        self.assertNotIn("неизвестно", text.split("Обнаружено:")[1])

    def test_story_links_and_html_escaping_safe(self):
        now = int(time.time())
        text = notice(1, [7, "<script>&", "bad name!", now - 5], now, "Europe/Moscow")
        self.assertNotIn("<script>", text)
        self.assertNotIn("javascript:", text)
        self.assertNotIn("@bad", text)
        self.assertNotIn("&", text)
        self.assertIn("ID 7", text)
        self.assertNotIn("t.me/", text)

    def test_story_09_10_queue_delivery_timezone_and_no_duplicates(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        vault = Vault(Path(tmp.name) / "p.sqlite", b"k" * 32, 99)
        self.addCleanup(vault.db.close)
        vault.record_consent(11)
        vault.authorize(11)
        data = vault.get(11)
        data.update(mode="watch", session="synthetic-key", snapshots={})
        vault.commit(data)
        store = QueueStore(11, "Asia/Yekaterinburg")
        account = NS(store=store)
        now = int(time.time())
        viewed = now - 60
        tz = ZoneInfo("Asia/Yekaterinburg")
        viewed_text = datetime.fromtimestamp(viewed, tz).strftime("%H:%M")
        detected_text = datetime.fromtimestamp(now, tz).strftime("%H:%M")
        if datetime.fromtimestamp(viewed, tz).date() != datetime.fromtimestamp(now, tz).date():
            viewed_text = datetime.fromtimestamp(viewed, tz).strftime("%d.%m.%Y, %H:%M")
            detected_text = datetime.fromtimestamp(now, tz).strftime("%d.%m.%Y, %H:%M")
        notes = [("7", [52, "Оля", "olya", viewed], now + 300, now)]
        queue(account, vault, data, notes, None)
        queue(account, vault, data, notes, None)
        self.assertEqual(len(store.sent), 1)
        method, payload = store.sent[0]
        self.assertEqual(method, "sendMessage")
        self.assertEqual(payload["parse_mode"], "HTML")
        self.assertTrue(payload["protect_content"])
        self.assertIn("Просмотр: " + viewed_text, payload["text"])
        self.assertIn("Обнаружено: " + detected_text, payload["text"])

    def test_story_19_queue_with_revoked_consent_sends_no_notice(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        vault = Vault(Path(tmp.name) / "p.sqlite", b"k" * 32, 99)
        self.addCleanup(vault.db.close)
        vault.record_consent(11)
        vault.authorize(11)
        data = vault.get(11)
        data.update(mode="watch", session="synthetic-key", snapshots={})
        vault.commit(data)
        vault.revoke_consent(11)
        store = QueueStore()
        account = NS(store=store)
        now = int(time.time())
        queue(account, vault, data, [("7", [52, "Оля", "", now - 5], now + 300, now)], None)
        self.assertEqual(store.sent, [])
        # Служебное сообщение об отключении всё ещё может быть доставлено.
        queue(account, vault, data, [], "Story Insights отключён.")
        self.assertEqual(len(store.says), 1)

    def test_story_07_08_two_lists_algorithm_is_preserved(self):
        first, _ = compare(None, {21: Viewer(21, "А", "", None)}, 100, 1000)
        second, notes = compare(first, {}, 200, 1000)
        self.assertFalse(notes)
        third, absent = compare(second, {}, 300, 1000)
        self.assertEqual(len(absent), 1)
        self.assertEqual(absent[0][0], 21)
        self.assertFalse(compare(second, {}, 800, 1000)[1])
        self.assertFalse(compare(second, {}, 300, 1100)[1])


if __name__ == "__main__":
    unittest.main()
