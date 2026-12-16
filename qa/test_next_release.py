"""Синтетические проверки от публичного входа до сохранённого состояния."""
from datetime import datetime, timezone
from types import SimpleNamespace
import json
from pathlib import Path
import tempfile
import unittest

from qa import test_native_access as native
from memory_v5 import feedback_signal
from archive_media import MAX_FILE, failure
from tools.story_insights import Monitor, Incomplete, snapshot
from ops.verify_local_release import quality_gates, LIVE_REPORTS


class Profile(unittest.TestCase):
    def setUp(self):
        self.f = native.NativeAccessTest()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.f.texts()

    def send(self, mid, text, author=9011, **fields):
        self.f.message(mid=mid, text=text, **{"from": {"id": author}}, **fields)

    def tasks(self):
        return self.f.store.memory.rows(11, 9011)

    def test_onboarding(self):
        for command in ("/start", "/connect", "/help"):
            self.f.command(command)
            first = self.f.jobs()[0][1]["text"]
            for term in ("Автоматизация чатов", "/connect", "/dialogs", "/tasks", "/privacy", "Groq"):
                self.assertIn(term, first)
            self.f.texts()
        self.f.command("/stories")
        self.assertIn("Story Insights", self.f.texts())

    def test_deferred_and_completed(self):
        self.send(1, "Когда освободишься, подпиши договор")
        self.assertEqual(self.tasks()[0]["assignee"], "owner")
        self.send(2, "Я уже подписал договор", 11)
        self.assertEqual([x["status"] for x in self.tasks()], ["COMPLETED"])

    def test_completed_wrong_action(self):
        self.send(1, "Подпиши договор")
        self.send(2, "Я прочитал договор", 11)
        self.send(3, "Я подписал договор", 9011)
        self.assertEqual(self.tasks()[0]["status"], "PENDING")

    def test_cancel_and_protection(self):
        self.send(1, "Проверь смету")
        self.send(2, "Смета больше не актуальна", has_protected_content=True)
        self.assertEqual(self.tasks()[0]["status"], "PENDING")
        self.send(3, "Смета больше не актуальна")
        self.assertEqual(self.tasks()[0]["status"], "CANCELLED")

    def test_negative_lifecycle_and_adjective_agreement(self):
        self.send(1, "Подпиши акт")
        for mid, text in enumerate(("Не отменяем", "Это не готово", "Видимо больше не актуально",
                                    "Не надо отменять", "Наверное, готово", "Если готово, напиши"), 2):
            self.send(mid, text, 11)
            self.assertEqual(self.tasks()[0]["status"], "PENDING", text)
        self.send(8, "Акт больше не актуален")
        self.assertEqual(self.tasks()[0]["status"], "CANCELLED")

    def test_relevance(self):
        self.send(1, "Передай соль")
        self.assertFalse(self.tasks())
        self.send(2, "Мне ещё предстоит оплатить страховку", 11)
        self.assertEqual(len(self.tasks()), 1)
        self.assertIsNone(self.tasks()[0]["due"])
        self.send(3, "Завтра в 17:00", 11)
        self.assertEqual(self.tasks()[0]["status"], "SCHEDULED")
        original = self.tasks()[0]["due"]
        self.send(4, "Перенеси на послезавтра в 17:00", 11)
        self.assertGreater(self.tasks()[0]["due"], original)

    def test_large_media(self):
        media = dict(file_id="synthetic", file_size=MAX_FILE + 1, mime_type="application/pdf", file_name="test.pdf")
        self.f.message(document=media, caption="Приложение")
        archive = self.f.store.archive
        data = archive.version(1)
        self.assertEqual(data["content_availability"], "telegram_size_limit")
        self.assertEqual(data["file_size"], media["file_size"])
        self.assertIn("20 МБ", archive.content(data))
        self.assertFalse(archive.step(lambda *_: self.fail()))
        self.f.command("/archive_status 9011")
        self.assertIn("20 МБ", self.f.texts())
        self.f.message(mid=2, document=media, has_protected_content=True)
        restricted = archive.version(2)
        self.assertEqual(restricted["content_availability"], "restricted")
        for key in ("file_name", "file_id", "mime_type", "file_size"):
            self.assertFalse(restricted.get(key))

    def test_polite_immediate_and_deferred_requests(self):
        for mid, text in enumerate(("Можешь сейчас передать соль?", "Погаси свет", "Принеси мне воды, пожалуйста"), 1):
            self.send(mid, text)
        self.assertFalse(self.tasks())
        self.send(4, "Как будет время, проверь договор")
        self.send(5, "Мне бы не забыть оплатить счёт", 11)
        self.assertEqual(len(self.tasks()), 2)

    def test_media_replay_and_transcript_integrity(self):
        from qa.search_fixture_250 import profile, message
        store, index = profile()
        self.addCleanup(store.db.close)
        voice = {"file_id": "sample", "duration": 3}
        message(store, text=None, voice=voice, now=self.f.now)
        enriched = dict(voice, file_size=3456, mime_type="audio/ogg")
        message(store, text=None, voice=enriched, now=self.f.now)
        self.assertEqual(store.db.execute("SELECT COUNT(*) FROM ja_versions").fetchone()[0], 1)
        event = message(store, mid=2, text=None, voice=enriched, now=self.f.now)
        self.assertTrue(index.record_transcript(11, event, "Проверь билеты", "GOOD", self.f.now))
        self.assertEqual(index.read_source(2)["transcript"], "Проверь билеты")
        blob = store.db.execute("SELECT data FROM ja_versions WHERE id=2").fetchone()[0]
        changed = store.unpack(blob) | {"file_size": 0}
        store.db.execute("UPDATE ja_versions SET data=? WHERE id=2", (store.pack(changed),))
        self.assertIsNone(index.read_source(2))

    def test_transport_refusal(self):
        error = native.bot.ApiError(400, category="telegram_size_limit")
        self.assertEqual(failure(error), ("telegram_size_limit", False, 0))

    def test_shadow(self):
        row = dict(owner=11, chat=9011, cid="11", intent="request", deadline=100, feedback="misclassified")
        def signal(items):
            return feedback_signal(items, 11, 9011, "11", "request", 50)
        self.assertEqual(signal([row]*5), "review")
        for change in (dict(owner=12), dict(chat=9012), dict(cid="12"), dict(deadline=50), dict(intent="other")):
            self.assertEqual(signal([row]*4+[row | change]), "insufficient")

    def test_synthetic_live_evidence_rejected(self):
        with tempfile.TemporaryDirectory() as output:
            reports = Path(output)
            for name in LIVE_REPORTS.values():
                (reports/name).write_text(json.dumps(dict(result="PASS", execution="SYNTHETIC")))
            gates = quality_gates(reports, "a"*40, "b"*64, next_release=True)
            self.assertTrue(all(gates[key] == "NO_GO" for key in LIVE_REPORTS))


class StoryTest(unittest.IsolatedAsyncioTestCase):
    async def test_pages_and_absence(self):
        now = datetime.now(timezone.utc)
        async def fetch(offset):
            uid = 10 if offset else 20
            return SimpleNamespace(count=2, users=[SimpleNamespace(id=uid, first_name="А", last_name="", username="viewer")],
                                   views=[SimpleNamespace(user_id=uid, date=now)], next_offset=None if offset else "p2")
        rows = await snapshot(fetch)
        monitor = Monitor(1, 2)
        def observe(value):
            return monitor.observe(1, 2, value, now)
        with self.assertRaises(ValueError):
            monitor.observe(3, 2, rows, now)
        for value in (rows, {}, rows, {}, None, {}, {}, rows, {}):
            self.assertEqual(observe(value), [])
        notes = observe({})
        self.assertEqual(len(notes), 2)
        self.assertIn("Просмотр исчез", notes[0])
        self.assertNotIn("Причина неизвестна", notes[0])
        self.assertEqual(observe({}), [])

    async def test_partial(self):
        async def partial(offset):
            return SimpleNamespace(count=1, users=[], views=[], next_offset=None)
        with self.assertRaises(Incomplete):
            await snapshot(partial)
