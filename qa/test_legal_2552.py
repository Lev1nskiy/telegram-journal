"""Legal QA 2.5.5.2: документы, согласие, реестр, старые пользователи и отзыв."""
from datetime import datetime, timezone
from contextlib import closing
import base64
import hashlib
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
from types import SimpleNamespace as NS
from unittest.mock import patch

from story_bridge import (
    CONSENT_STATUS_LABELS,
    LEGACY_CONSENT_NOTICE,
    LOGIN_PROMPT,
    STORY_NOTICE_EXPLANATION,
    Vault,
    handle,
    handle_callback,
)
from story_legal import (
    CONSENT_PATH,
    CONSENT_SHA256,
    CONSENT_TEXT,
    CONSENT_TITLE,
    CONSENT_VERSION,
    POLICY_PATH,
    POLICY_SHA256,
    POLICY_TEXT,
    POLICY_TITLE,
    POLICY_VERSION,
    document_identity,
    document_chunks,
    utf16_units,
)
from story_service import consent_notice, queue


class MemoryDB:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class FakeStore:
    def __init__(self, owner=11, vault=None, zone="Europe/Moscow"):
        self.owner = owner
        self.stories = vault
        self.values = {("owner",): owner, ("memory_timezone", owner): zone}
        self.sent = []
        self.says = []
        self.db = MemoryDB()
        self.memory = NS(zone=lambda _owner: zone)

    def get(self, *key):
        return self.values.get(key)

    def put(self, value, *key, **kwargs):
        self.values[key] = value

    def forget(self, *key):
        self.values.pop(key, None)

    def send(self, method, **payload):
        self.sent.append((method, payload))

    def say(self, owner, body):
        self.says.append(body)
        self.sent.append(("sendMessage", {"chat_id": owner, "text": body}))


def callback(owner, data, message_id=50):
    return {
        "id": "cb-1",
        "from": {"id": owner},
        "data": data,
        "message": {
            "message_id": message_id,
            "chat": {"id": owner, "type": "private"},
            "from": {"id": 99, "is_bot": True},
            "text": "card",
        },
    }


def direct(text):
    return {"text": text, "from": {"id": 11}, "chat": {"id": 11, "type": "private"}}


class Legal2552(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "profiles.sqlite"
        self.vault = Vault(self.path, b"k" * 32, 99)
        self.addCleanup(self.vault.db.close)
        self.store = FakeStore(11, self.vault)

    def sent_text(self):
        return "\n".join(p.get("text", "") for _, p in self.store.sent)

    def sent_documents(self):
        docs = []
        for method, payload in self.store.sent:
            if method != "sendDocument":
                continue
            marker = payload.get("_journal_document") or {}
            raw = base64.b64decode(marker.get("content", ""), validate=True).decode("utf-8")
            docs.append((marker.get("filename"), raw, payload.get("caption", "")))
        return docs

    def test_legal_01_03_documents_accessible_before_auth_and_operator_details(self):
        self.assertTrue(handle(self.store, 11, direct("/privacy")))
        docs = self.sent_documents()
        self.assertEqual(len(docs), 1)
        filename, joined, caption = docs[0]
        self.assertEqual(filename, f"story-insights-privacy-policy-v{POLICY_VERSION}.md")
        self.assertEqual(joined, POLICY_TEXT)
        self.assertIn(POLICY_TITLE, caption)
        self.assertFalse([p for m, p in self.store.sent if m == "sendMessage"])
        self.assertIn("Филимонов Станислав Дмитриевич", joined)
        self.assertIn("Таганрог, ул. Петровская 104Б", joined)
        self.assertIn("nemowectern@gmail.com", joined)
        self.assertIn("https://t.me/mainvibecode", joined)
        for section in ("1. Общие положения", "3. Категории персональных данных", "11. Права субъектов",
                        "12. Отключение Story Insights", "16. Контакты Оператора"):
            self.assertIn(section, joined)
        self.assertNotIn("ИНН", joined)
        self.assertNotIn("ОГРН", joined)
        self.store.sent.clear()
        self.assertTrue(handle(self.store, 11, direct("/consent")))
        consent_texts = [p.get("text", "") for method, p in self.store.sent if method == "sendMessage"]
        joined_status = "\n".join(consent_texts)
        self.assertIn(CONSENT_TITLE, joined_status)
        self.assertIn("Статус: не предоставлено", joined_status)
        self.assertNotIn("Согласие предоставляется добровольно", joined_status)
        docs = self.sent_documents()
        self.assertEqual(len(docs), 1)
        filename, joined, caption = docs[0]
        self.assertEqual(filename, f"story-insights-consent-v{CONSENT_VERSION}.md")
        self.assertEqual(joined, CONSENT_TEXT)
        self.assertIn(CONSENT_TITLE, caption)
        self.assertIn("Согласие предоставляется добровольно", joined)
        self.assertNotIn("2. Назначение Story Insights", joined)
        self.assertEqual(hashlib.sha256(POLICY_PATH.read_bytes()).hexdigest(), POLICY_SHA256)
        self.assertEqual(hashlib.sha256(CONSENT_PATH.read_bytes()).hexdigest(), CONSENT_SHA256)

    def test_legal_02_consent_is_separate_document(self):
        self.assertNotEqual(POLICY_TEXT, CONSENT_TEXT)
        self.assertIn("Согласие на обработку персональных данных", CONSENT_TEXT)
        self.assertNotIn("Политика обработки", CONSENT_TEXT)
        self.assertIn("Политика обработки", POLICY_TEXT)
        self.assertNotIn("Согласие на обработку персональных данных\n", POLICY_TEXT.split("## 1.")[0])

    def test_legal_04_05_06_07_consent_record_and_idempotency(self):
        handle(self.store, 11, direct("/login"))
        state = self.vault.get(11)
        token = state["offer"]
        self.assertEqual(state["mode"], "confirm")
        # До согласия QR не создаётся и подтверждение отклоняется.
        self.assertEqual(self.vault.confirm_login(11, token), "consent_required")
        self.assertEqual(self.vault.get(11)["mode"], "confirm")
        self.assertFalse(self.vault.has_valid_consent(11))
        handle_callback(self.store, 11, callback(11, f"sl:{token}:connect"))
        self.assertEqual(self.vault.get(11)["mode"], "qr")
        record = self.vault.get_consent(11)
        self.assertEqual(record["user_id"], 11)
        self.assertEqual(record["feature"], "story_insights")
        self.assertEqual(record["policy_version"], POLICY_VERSION)
        self.assertEqual(record["policy_sha256"], POLICY_SHA256)
        self.assertEqual(record["consent_version"], CONSENT_VERSION)
        self.assertEqual(record["consent_sha256"], CONSENT_SHA256)
        self.assertEqual(record["consent_status"], "ACTIVE")
        self.assertIsNone(record["revoked_at"])
        self.assertEqual(record["acceptance_method"], "button_accept")
        for field in ("consent_id", "accepted_at", "created_at", "updated_at"):
            self.assertTrue(record[field])
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM consents").fetchone()[0], 1)
            raw = db.execute("SELECT data FROM consents").fetchone()[0]
            self.assertNotIn(b"synthetic-key", raw)
            self.assertNotIn(b"session", raw)
        before = dict(self.vault.get_consent(11))
        self.assertEqual(self.vault.record_consent(11), before)
        handle_callback(self.store, 11, callback(11, f"sl:{token}:connect", 51))
        self.assertEqual(self.vault.get_consent(11)["consent_id"], before["consent_id"])
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM consents").fetchone()[0], 1)

    def test_legal_08_foreign_callback_cannot_grant_consent_or_edit_other_user(self):
        handle(self.store, 11, direct("/login"))
        state = self.vault.get(11)
        token = state["offer"]
        # Чужой отправитель не может принять согласие за 11.
        handle_callback(self.store, 11, callback(33, f"sl:{token}:connect"))
        self.assertFalse(self.vault.has_valid_consent(11))
        self.assertEqual(self.vault.get(11)["mode"], "confirm")
        self.store.owner = 33
        self.vault.authorize(33)
        token33 = self.vault.get(33)["offer"]
        self.vault.record_consent(33)
        before = self.vault.get_consent(33)["consent_id"]
        self.assertNotEqual(self.vault.consent_index(11), self.vault.consent_index(33))
        self.assertEqual(self.vault.get_consent(33)["consent_id"], before)
        self.assertIsNone(self.vault.get_consent(11))

    def test_legal_09_consent_persists_after_restart(self):
        self.vault.record_consent(11)
        reopened = Vault(self.path, b"k" * 32, 99)
        self.addCleanup(reopened.db.close)
        self.assertTrue(reopened.has_valid_consent(11))
        self.assertEqual(reopened.get_consent(11)["policy_sha256"], POLICY_SHA256)
        other_bot = Vault(self.path, b"k" * 32, 100)
        self.addCleanup(other_bot.db.close)
        self.assertIsNone(other_bot.get_consent(11))

    def test_legal_10_11_12_revoke_stops_monitoring_without_touching_other_modules(self):
        self.vault.record_consent(11)
        self.vault.authorize(11)
        data = self.vault.get(11)
        data.update(mode="watch", session="synthetic-key", snapshots={})
        self.vault.commit(data)
        self.assertTrue(self.vault.has_valid_consent(11))
        now = int(time.time())
        account = NS(store=self.store)
        queue(account, self.vault, data, [("7", [52, "Оля", "olya", now - 60], now + 300, now)], None)
        self.assertTrue(any("Просмотр исчез" in p.get("text", "") for _, p in self.store.sent))
        self.store.sent.clear()
        self.vault.revoke_consent(11)
        rev = self.vault.get_consent(11)
        self.assertEqual(rev["consent_status"], "REVOKED")
        self.assertTrue(rev["revoked_at"])
        self.assertFalse(self.vault.has_valid_consent(11))
        queue(account, self.vault, data, [("8", [53, "Пётр", "", now - 60], now + 300, now)], None)
        self.assertFalse(any("Просмотр исчез" in p.get("text", "") for _, p in self.store.sent))
        # Отзыв идемпотентен и не создаёт фиктивных записей.
        self.assertEqual(self.vault.revoke_consent(11)["revoked_at"], rev["revoked_at"])
        # Другие модули не затронуты: команды и справка продолжают работать.
        from journal_commands import REGISTRY, onboarding
        for command in ("tasks", "reminders", "help", "privacy", "consent"):
            self.assertIn(command, REGISTRY)
        self.assertIn("/tasks", onboarding())

    def test_legal_13_existing_watch_without_consent_is_paused_and_not_faked(self):
        # Существующий профиль watch без записи согласия.
        self.vault.authorize(11)
        data = self.vault.get(11)
        data.update(mode="watch", session="synthetic-key", snapshots={"7": {"seen": []}})
        self.vault.commit(data)
        data = self.vault.get(11)
        self.assertIsNone(self.vault.get_consent(11))
        account = NS(store=self.store)
        token = data.get("offer")
        consent_notice(account, self.vault, data)
        self.assertEqual(len(self.store.sent), 1)
        method, payload = self.store.sent[0]
        self.assertEqual(method, "sendMessage")
        self.assertEqual(payload["text"], LEGACY_CONSENT_NOTICE)
        labels = [b["text"] for row in payload["reply_markup"]["inline_keyboard"] for b in row]
        self.assertEqual(labels, ["Документы", "Даю согласие", "Отключить Story Insights"])
        self.assertTrue(token)
        self.assertIsNone(self.vault.get_consent(11))  # фиктивное согласие не создано
        self.vault.commit(data, 3600)
        consent_notice(account, self.vault, data)
        self.assertEqual(len(self.store.sent), 1)  # уведомление не повторяется
        # Принятие согласия без повторной авторизации возобновляет существующий watch.
        with self.vault.lock:
            state = self.vault.get(11)
            self.assertEqual(state["mode"], "watch")
        handle_callback(self.store, 11, callback(11, f"sl:{token}:connect"))
        self.assertTrue(self.vault.has_valid_consent(11))
        self.assertEqual(self.vault.get(11)["mode"], "watch")
        due = self.vault.db.execute("SELECT due FROM profiles WHERE k=?", (self.vault.index(11),)).fetchone()[0]
        self.assertLessEqual(due, int(time.time()) + 1)

    def test_legal_14_policy_version_change_requires_new_consent(self):
        self.vault.record_consent(11)
        self.assertTrue(self.vault.has_valid_consent(11))
        with patch("story_bridge.POLICY_VERSION", "2.0"):
            self.assertFalse(self.vault.has_valid_consent(11))
            self.assertEqual(self.vault.consent_state(11)[0], "outdated")
        self.assertTrue(self.vault.has_valid_consent(11))

    def test_legal_15_documents_available_after_disconnect(self):
        self.vault.record_consent(11)
        self.vault.authorize(11)
        data = self.vault.get(11)
        data.update(mode="watch", session="synthetic-key")
        self.vault.commit(data)
        self.vault.authorize(11, revoke=True)
        self.assertEqual(self.vault.consent_state(11)[0], "revoked")
        self.assertTrue(handle(self.store, 11, direct("/privacy")))
        docs = self.sent_documents()
        self.assertEqual(len(docs), 1)
        self.assertIn(POLICY_TITLE, docs[0][1])
        self.store.sent.clear()
        self.assertTrue(handle(self.store, 11, direct("/consent")))
        self.assertIn("Статус: отозвано", self.sent_text())
        docs = self.sent_documents()
        self.assertEqual(len(docs), 1)
        self.assertIn("Согласие предоставляется добровольно", docs[0][1])

    def test_legal_16_17_documents_have_no_unverified_guarantees_and_match_actual_data(self):
        joined = "\n".join(document_chunks(POLICY_TEXT)) + "\n" + "\n".join(document_chunks(CONSENT_TEXT))
        for forbidden in ("абсолютная безопасность", "абсолютной безопасности", "невозможность утечки",
                          "военное шифрование", "военного шифрования", "полная анонимность", "гарантированная конфиденциальность"):
            self.assertNotIn(forbidden, joined.lower())
        self.assertIn("официальный API Telegram", POLICY_TEXT)
        self.assertIn("не передаёт авторизационные сессии", POLICY_TEXT)
        self.assertIn("Story Insights", POLICY_TEXT)
        self.assertIn("152-ФЗ", POLICY_TEXT)
        self.assertIn("Согласие", CONSENT_TEXT)
        self.assertIn("обучения сторонних моделей", CONSENT_TEXT)

    def test_legal_18_subject_request_report_and_erase(self):
        self.vault.record_consent(11)
        self.vault.authorize(11)
        data = self.vault.get(11)
        data.update(mode="watch", session="synthetic-key", snapshots={"1": {"seen": []}})
        self.vault.commit(data)
        report = self.vault.subject_report(11)
        self.assertTrue(report["profile_present"])
        self.assertEqual(report["profile_mode"], "watch")
        self.assertEqual(report["consent_status"], "ACTIVE")
        self.assertNotIn("session", report)
        erased = self.vault.erase_subject(11)
        self.assertTrue(erased["erased"])
        self.assertTrue(erased["consent_record_removed"])
        self.assertIsNone(self.vault.get(11))
        self.assertIsNone(self.vault.get_consent(11))
        self.assertFalse(self.vault.subject_report(11)["profile_present"])

    def test_documents_split_without_exceeding_telegram_limit(self):
        for text in (POLICY_TEXT, CONSENT_TEXT):
            chunks = document_chunks(text)
            self.assertTrue(chunks)
            self.assertTrue(all(0 < utf16_units(chunk) <= 3900 for chunk in chunks))
            compact = "".join(chunks).replace("\n", "").replace("\r", " ")
            self.assertIn("Филимонов Станислав Дмитриевич", compact)
            self.assertIn("Таганрог, ул. Петровская 104Б", compact)
            self.assertIn("nemowectern@gmail.com", compact)
            self.assertIn("https://t.me/mainvibecode", compact)
        self.assertIn("Филимонову Станиславу Дмитриевичу", CONSENT_TEXT)

    def test_status_active_and_revoke_via_command(self):
        self.vault.record_consent(11)
        self.vault.authorize(11)
        data = self.vault.get(11)
        data.update(mode="watch", session="synthetic-key", snapshots={}, planned=5, last=int(time.time()))
        self.vault.commit(data)
        handle(self.store, 11, direct("/stories"))
        text = self.sent_text()
        self.assertIn("Статус: подключён", text)
        self.assertIn("Последняя полная проверка", text)
        self.assertIn("через 5 с", text)
        self.assertIn(STORY_NOTICE_EXPLANATION, text)
        self.assertTrue(any("Отключить Story Insights" in str(p.get("reply_markup", "")) for _, p in self.store.sent))
        handle(self.store, 11, direct("/stories_off"))
        self.assertEqual(self.vault.get(11)["mode"], "revoke")
        self.assertEqual(self.vault.consent_state(11)[0], "revoked")

    def test_status_planned_zero_is_not_rendered_as_zero_seconds(self):
        self.vault.record_consent(11)
        self.vault.authorize(11)
        data = self.vault.get(11)
        data.update(mode="watch", session="synthetic-key", snapshots={}, planned=0, last=int(time.time()))
        self.vault.commit(data)
        self.assertTrue(handle(self.store, 11, direct("/stories")))
        text = self.sent_text()
        self.assertIn("Последняя полная проверка", text)
        self.assertIn("Следующая проверка: выполняется", text)
        self.assertNotIn("через 0 с", text)


if __name__ == "__main__":
    unittest.main()
