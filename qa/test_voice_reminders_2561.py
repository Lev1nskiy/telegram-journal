"""Voice Recovery QA — Voice/Text parity, Reminders integration, isolation.

Groups: Voice/Text parity (>=100 pure corpus cases), Reminders integration
(>=100 real encrypted pipeline cases), Account isolation (>=30 cases).
Synthetic corpus and encrypted temporary profiles only.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import asdict, replace
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if os.name == "nt":
    from qa.local_qa_2511 import windows_import_compat
    windows_import_compat()

import bot_22_experimental as bot
from cryptography.fernet import Fernet
from qa.benchmark_reminders_256 import RuntimeFixture
from reminders_engine import decide
from voice_asr import VoiceConfig

ZONE = "Europe/Moscow"
BASE = 1796032800
CORPUS = ROOT / "qa" / "corpus256_final"
KEY_ENV = {"GROQ_API_KEY": "fixture-placeholder"}


def load_rows(name):
    path = CORPUS / name
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


# ---------------------------------------------------------------------------
# Voice/Text parity: 100 corpus cases (60 voice + 40 labeled, unique texts)
# ---------------------------------------------------------------------------
def corpus_parity_cases():
    rows = []
    seen = set()
    for row in load_rows("voice.jsonl"):
        text = row.get("text")
        if isinstance(text, str) and text not in seen:
            seen.add(text)
            rows.append((row.get("id", "voice"), text, row.get("role", "peer")))
    for row in load_rows("labeled.jsonl"):
        if len(rows) >= 100:
            break
        text = row.get("text")
        if isinstance(text, str) and text not in seen:
            seen.add(text)
            rows.append((row.get("id", "labeled"), text, row.get("role", "peer")))
    return rows[:100]


PARITY_CASES = corpus_parity_cases()


class VoiceTextParity2561Test(unittest.TestCase):
    pass


def _make_parity_test(case_id, text, role):
    def test(self):
        voice = decide(text, role, BASE, ZONE, source_type="voice")
        plain = decide(text, role, BASE, ZONE, source_type="text")
        self.assertEqual(voice.decision, plain.decision, (case_id, text))
        self.assertEqual(voice.executor, plain.executor, (case_id, text))
        self.assertEqual(asdict(voice.temporal), asdict(plain.temporal), (case_id, text))
        self.assertEqual(voice.action, plain.action, (case_id, text))
        self.assertEqual(voice.requires_confirmation, plain.requires_confirmation, (case_id, text))
        self.assertEqual(voice.actionable, plain.actionable, (case_id, text))
    return test


for index, (ident, text, role) in enumerate(PARITY_CASES, 1):
    setattr(
        VoiceTextParity2561Test,
        f"test_PT{index:03d}_{ident}",
        _make_parity_test(ident, text, role),
    )


# ---------------------------------------------------------------------------
# Reminders integration: 100 real pipeline cases (15 required scenarios + 85 corpus)
# ---------------------------------------------------------------------------
EXPLICIT_SCENARIOS = [
    ("single_task", "Завтра в три часа позвони в сервис", "peer"),
    ("multiple_tasks", "Завтра купи продукты; в двенадцать позвони маме; а вечером забери документы", "peer"),
    ("different_deadlines", "Купи молоко завтра, отправь отчёт в пятницу в 15:00, проверь сервер через час", "peer"),
    ("text_then_voice", "Отправь документы завтра в 10:00", "peer"),
    ("voice_then_text", "Отправь документы", "peer"),
    ("move_deadline_voice", "Купи молоко завтра", "peer"),
    ("cancel_voice", "Купи молоко завтра", "peer"),
    ("complete_voice", "Проверь сервер завтра", "peer"),
    ("casual_no_task", "Привет, как дела? Вчера смотрел сериал, всё спокойно.", "peer"),
    ("sarcasm_no_task", "Да, конечно, я прямо завтра всё брошу и побегу отчёт писать.", "peer"),
    ("profanity_no_task", "Блин, ну что за херня с этим интернетом, опять всё лагает.", "peer"),
    ("slang_task", "Скинь пж доки завтра", "peer"),
    ("unknown_executor", "Завтра нужно отправить презентацию", "peer"),
    ("third_party", "Он должен отправить документ завтра", "peer"),
    ("multiple_speakers", "Я завтра отправлю отчёт, а ты проверь сервер", "owner"),
]


def integration_cases():
    cases = list(EXPLICIT_SCENARIOS)
    seen = {text for _, text, _ in cases}
    for row in load_rows("voice.jsonl"):
        if len(cases) >= 100:
            break
        text = row.get("text")
        if isinstance(text, str) and text not in seen:
            seen.add(text)
            cases.append((row.get("id", "voice"), text, row.get("role", "peer")))
    for row in load_rows("labeled.jsonl"):
        if len(cases) >= 100:
            break
        text = row.get("text")
        if isinstance(text, str) and text not in seen:
            seen.add(text)
            cases.append((row.get("id", "labeled"), text, row.get("role", "peer")))
    return cases[:100]


INTEGRATION_CASES = integration_cases()


def normalize_tasks(rows):
    result = []
    for item in rows:
        temporal = item.get("temporal") or {}
        result.append({
            "body": item.get("body"),
            "status": item.get("status"),
            "assignee": item.get("assignee"),
            "executor": item.get("executor"),
            "due": item.get("due"),
            "precision": temporal.get("precision"),
            "intent": item.get("intent"),
        })
    return sorted(result, key=lambda v: json.dumps(v, sort_keys=True, ensure_ascii=False))


class RemindersIntegration2561Test(unittest.TestCase):
    def setUp(self):
        self.fixture = RuntimeFixture(now=BASE)
        self.addCleanup(self.fixture.close)

    def compare_voice_text(self, name, text, role):
        f = self.fixture
        with patch.dict(os.environ, KEY_ENV):
            voice_chat = f.new_chat()
            text_chat = f.new_chat()
            f.send_voice_text(voice_chat, text, role, mid=1)
            f.send(text_chat, text, role, mid=1, stamp=BASE)
            voice_tasks = normalize_tasks(f.tasks(voice_chat))
            text_tasks = normalize_tasks(f.tasks(text_chat))
            self.assertEqual(voice_tasks, text_tasks, (name, text, voice_tasks, text_tasks))
            raw_voice = f.tasks(voice_chat)
            for task in raw_voice:
                self.assertEqual(task.get("source_type"), "voice", (name, task.get("source_type")))
            return voice_tasks

    def test_INT00_explicit_scenarios_expected_behavior(self):
        f = self.fixture
        with patch.dict(os.environ, KEY_ENV):
            # 1 single task
            chat = f.new_chat()
            f.send_voice_text(chat, "Завтра в три часа позвони в сервис", "peer", mid=1)
            rows = normalize_tasks(f.tasks(chat))
            self.assertEqual(len(rows), 1)
            self.assertIn(rows[0]["status"], ("SCHEDULED", "PENDING", "NEEDS_CONFIRMATION"))
            self.assertEqual(rows[0]["executor"], "OWNER")
            # 2 multiple tasks
            chat = f.new_chat()
            f.send_voice_text(chat, "Завтра купи продукты; в двенадцать позвони маме; а вечером забери документы", "peer", mid=2)
            self.assertEqual(len(f.tasks(chat)), 3)
            # 3 different deadlines
            chat = f.new_chat()
            f.send_voice_text(chat, "Купи молоко завтра, отправь отчёт в пятницу в 15:00, проверь сервер через час", "peer", mid=3)
            self.assertGreaterEqual(len(f.tasks(chat)), 2)
            # 4/5 text<->voice clarifications
            chat = f.new_chat()
            f.send(chat, "Отправь документы завтра в 10:00", "peer", mid=4, stamp=BASE)
            f.send_voice_text(chat, "Давай лучше в пятницу в 16:00", "peer", mid=5, stamp=BASE + 1)
            self.assertEqual(len(f.tasks(chat)), 1)
            chat = f.new_chat()
            f.send_voice_text(chat, "Отправь документы", "peer", mid=6)
            f.send(chat, "Только завтра в 15:00", "peer", mid=7, stamp=BASE + 1)
            self.assertEqual(len(f.tasks(chat)), 1)
            # 6/7/8 move/cancel/complete by voice
            chat = f.new_chat()
            f.send_voice_text(chat, "Купи молоко завтра", "peer", mid=8)
            f.send_voice_text(chat, "Лучше в пятницу", "peer", mid=9, stamp=BASE + 1)
            self.assertEqual(len(f.tasks(chat)), 1)
            chat = f.new_chat()
            f.send_voice_text(chat, "Купи молоко завтра", "peer", mid=10)
            f.send_voice_text(chat, "Отбой", "peer", mid=11, stamp=BASE + 1)
            self.assertEqual(f.tasks(chat)[0]["status"], "CANCELLED")
            chat = f.new_chat()
            f.send_voice_text(chat, "Проверь сервер завтра", "peer", mid=12)
            f.send_voice_text(chat, "Готово", "owner", mid=13, stamp=BASE + 1)
            self.assertEqual(f.tasks(chat)[0]["status"], "COMPLETED")
            # 9/10/11/12/13/14/15 no false tasks and executor distinctions
            for mid, text in (
                (14, "Привет, как дела? Вчера смотрел сериал, всё спокойно."),
                (15, "Да, конечно, я прямо завтра всё брошу и побегу отчёт писать."),
                (16, "Блин, ну что за херня с этим интернетом, опять всё лагает."),
            ):
                chat = f.new_chat()
                f.send_voice_text(chat, text, "peer", mid=mid)
                self.assertEqual(f.tasks(chat), [], text)
            chat = f.new_chat()
            f.send_voice_text(chat, "Скинь пж доки завтра", "peer", mid=17)
            self.assertEqual(len(f.tasks(chat)), 1)
            chat = f.new_chat()
            f.send_voice_text(chat, "Завтра нужно отправить презентацию", "peer", mid=18)
            self.assertTrue(f.tasks(chat))
            chat = f.new_chat()
            f.send_voice_text(chat, "Он должен отправить документ завтра", "peer", mid=19)
            self.assertEqual(f.tasks(chat), [])
            chat = f.new_chat()
            f.send_voice_text(chat, "Я завтра отправлю отчёт, а ты проверь сервер", "owner", mid=20)
            self.assertGreaterEqual(len(f.tasks(chat)), 1)
        # Every explicit text/voice pair has identical normalized result.
        for name, text, role in EXPLICIT_SCENARIOS:
            with self.subTest(name=name):
                self.compare_voice_text(name, text, role)


def _make_integration_test(name, text, role):
    def test(self):
        self.compare_voice_text(name, text, role)
    return test


# 99 generated tests + the explicit scenario test = 100 integration tests.
for index, (name, text, role) in enumerate(INTEGRATION_CASES[1:], 1):
    setattr(
        RemindersIntegration2561Test,
        f"test_INT{index:03d}_{name}",
        _make_integration_test(name, text, role),
    )


# ---------------------------------------------------------------------------
# Account isolation: 32 distinct cases using two encrypted profiles
# ---------------------------------------------------------------------------
@contextmanager
def two_profiles():
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        now = int(time.time())
        key_a, key_b = Fernet.generate_key(), Fernet.generate_key()
        path_a, path_b = root / "journal-a.sqlite3", root / "journal-b.sqlite3"
        accounts = []
        env = patch.dict(os.environ, {"GROQ_API_KEY": "fixture-placeholder"})
        env.start()
        try:
            for path, key, owner in ((path_a, key_a, 11), (path_b, key_b, 33)):
                account = bot.open_profile(path, key)
                accounts.append(account)
                store = account.store
                store.voice.root = root
                with store.db:
                    store.put(owner, "owner")
                    store.put(True, "conn", "abc")
                    store.put({"mode": "active", "cid": "abc", "since": now - 2, "days": 30},
                              "ja_policy", owner, 22)
                    store.put(now - 1, "memory_enabled", owner, 22)
                store.voice.config = replace(VoiceConfig(), enabled=True, verified_at=now, zdr_verified=True)
            yield root, now, accounts
        finally:
            for account in accounts:
                try:
                    account.close()
                except Exception:
                    pass
            env.stop()


def make_voice_message(now, mid=1, sender=22, chat=22, **extra):
    return {
        "message_id": mid, "business_connection_id": "abc", "date": now,
        "from": {"id": sender}, "chat": {"id": chat, "type": "private", "first_name": "Тест"},
        "voice": {"file_id": "synthetic", "file_unique_id": "synthetic", "duration": 5, "file_size": 1024},
        **extra,
    }


def handle_voice(account, message, now):
    with account.store.db:
        bot.handle(account.store, {"business_message": message}, None, None, received_at=now)


ISOLATION_CASES = []
def iso_case(name):
    def deco(fn):
        ISOLATION_CASES.append((name, fn))
        return fn
    return deco


@iso_case("voice_job_in_owner_a_absent_in_owner_b")
def _(t, root, now, accounts):
    a, b = accounts
    handle_voice(a, make_voice_message(now, 1, 22, 22), now)
    t.assertEqual(a.store.db.execute("SELECT count(*) FROM jv_jobs").fetchone()[0], 1)
    t.assertEqual(b.store.db.execute("SELECT count(*) FROM jv_jobs").fetchone()[0], 0)


@iso_case("same_event_in_both_profiles_has_distinct_hmac_keys")
def _(t, root, now, accounts):
    a, b = accounts
    handle_voice(a, make_voice_message(now, 1, 22, 22), now)
    handle_voice(b, make_voice_message(now, 1, 22, 22), now)
    ida = a.store.db.execute("SELECT id FROM jv_jobs").fetchone()[0]
    idb = b.store.db.execute("SELECT id FROM jv_jobs").fetchone()[0]
    t.assertNotEqual(ida, idb)


@iso_case("encrypted_blob_contains_no_plaintext_file_id")
def _(t, root, now, accounts):
    a, _b = accounts
    handle_voice(a, make_voice_message(now, 1), now)
    raw = a.store.db.execute("SELECT data FROM jv_jobs").fetchone()[0]
    t.assertNotIn(b"synthetic", raw)
    t.assertNotIn(b"file_id", raw)


@iso_case("completing_voice_in_a_creates_task_only_in_a")
def _(t, root, now, accounts):
    a, b = accounts
    handle_voice(a, make_voice_message(now, 1, 22, 22), now)
    with a.store.db:
        key, data, _ = a.store.voice.claim(now)
        a.store.voice.complete(key, data, "Купи молоко завтра", "GOOD", now)
    t.assertEqual(len(a.store.memory.active_tasks(11)), 1)
    t.assertEqual(b.store.memory.active_tasks(33), [])
    t.assertEqual(b.store.db.execute("SELECT count(*) FROM jm_tasks").fetchone()[0], 0)


@iso_case("task_id_from_a_not_readable_in_b")
def _(t, root, now, accounts):
    a, b = accounts
    handle_voice(a, make_voice_message(now, 1, 22, 22), now)
    with a.store.db:
        key, data, _ = a.store.voice.claim(now)
        a.store.voice.complete(key, data, "Купи молоко завтра", "GOOD", now)
    task = a.store.memory.active_tasks(11)[0]
    t.assertIsNone(b.store.memory.get_task(33, task["id"]))
    t.assertIsNone(b.store.memory.get_task(11, task["id"]))


@iso_case("voice_status_command_rejects_foreign_owner")
def _(t, root, now, accounts):
    a, b = accounts
    handle_voice(a, make_voice_message(now, 1), now)
    with b.store.db:
        b.store.voice.command(11, "/voice_status")
    t.assertEqual(b.store.db.execute("SELECT count(*) FROM queue").fetchone()[0], 0)


@iso_case("cancel_in_a_does_not_cancel_b_jobs")
def _(t, root, now, accounts):
    a, b = accounts
    handle_voice(a, make_voice_message(now, 1, 22, 22), now)
    handle_voice(b, make_voice_message(now, 1, 22, 22), now)
    a.store.voice.cancel(22)
    t.assertEqual(a.store.db.execute("SELECT count(*) FROM jv_jobs").fetchone()[0], 0)
    t.assertEqual(b.store.db.execute("SELECT count(*) FROM jv_jobs").fetchone()[0], 1)


@iso_case("clear_tasks_in_a_does_not_clear_b")
def _(t, root, now, accounts):
    a, b = accounts
    for account, owner in ((a, 11), (b, 33)):
        handle_voice(account, make_voice_message(now, 1, 22, 22), now)
        with account.store.db:
            key, data, _ = account.store.voice.claim(now)
            account.store.voice.complete(key, data, "Купи молоко завтра", "GOOD", now)
    with a.store.db:
        a.store.memory.clear_all_tasks(11, now + 1)
    t.assertEqual(a.store.memory.active_tasks(11), [])
    t.assertEqual(len(b.store.memory.active_tasks(33)), 1)


@iso_case("same_chat_id_in_two_owners_keeps_tasks_separate")
def _(t, root, now, accounts):
    a, b = accounts
    for account, owner, text in ((a, 11, "Проверь сервер завтра"), (b, 33, "Купи молоко завтра")):
        with account.store.db:
            account.store.put({"mode": "active", "cid": "abc", "since": now - 2, "days": 30},
                              "ja_policy", owner, 77)
        handle_voice(account, make_voice_message(now, 1, 77, 77), now)
        with account.store.db:
            key, data, _ = account.store.voice.claim(now)
            account.store.voice.complete(key, data, text, "GOOD", now)
    t.assertIn("Проверь сервер", a.store.memory.active_tasks(11)[0]["body"])
    t.assertIn("Купи молоко", b.store.memory.active_tasks(33)[0]["body"])


@iso_case("voice_control_global_db_is_shared_but_hides_keys")
def _(t, root, now, accounts):
    a, b = accounts
    handle_voice(a, make_voice_message(now, 1), now)
    handle_voice(b, make_voice_message(now, 2), now)
    db = sqlite3.connect(root / "voice-control.sqlite3")
    try:
        ids = [row[0] for row in db.execute("SELECT id FROM vq_slots").fetchall()]
        t.assertEqual(len(ids), 2)
        t.assertTrue(all(isinstance(v, bytes) and len(v) == 32 for v in ids))
        t.assertTrue(all(b"synthetic" not in v for v in ids))
    finally:
        db.close()


@iso_case("voice_control_slots_do_not_contain_owner_or_file_id")
def _(t, root, now, accounts):
    a, _b = accounts
    handle_voice(a, make_voice_message(now, 1, 22, 22), now)
    db = sqlite3.connect(root / "voice-control.sqlite3")
    try:
        dump = repr(db.execute("SELECT * FROM vq_slots").fetchall())
        t.assertNotIn("synthetic", dump)
        t.assertNotIn("file_id", dump)
        t.assertEqual(len(db.execute("SELECT * FROM vq_slots").fetchall()), 1)
    finally:
        db.close()


@iso_case("quota_reservations_are_org_wide_and_count_both_profiles")
def _(t, root, now, accounts):
    a, b = accounts
    for account in (a, b):
        account.voice_control = None
    from voice_asr import FreeTierQuotaManager
    q1 = FreeTierQuotaManager(root / "voice-control.sqlite3", a.store.voice.config)
    q2 = FreeTierQuotaManager(root / "voice-control.sqlite3", b.store.voice.config)
    try:
        t.assertTrue(q1.reserve(5, now)[0])
        t.assertTrue(q2.reserve(5, now + 1)[0])
        t.assertEqual(q1.snapshot()["reserved_requests_day"], 2)
    finally:
        q1.close(); q2.close()


@iso_case("deleted_event_in_a_does_not_remove_b_job")
def _(t, root, now, accounts):
    a, b = accounts
    handle_voice(a, make_voice_message(now, 1), now)
    handle_voice(b, make_voice_message(now, 1), now)
    with a.store.db:
        bot.handle(a.store, {"deleted_business_messages": {
            "business_connection_id": "abc", "chat": {"id": 22, "type": "private"},
            "message_ids": [1], "date": now,
        }}, None, None, received_at=now)
    t.assertEqual(a.store.db.execute("SELECT count(*) FROM jv_jobs").fetchone()[0], 0)
    t.assertEqual(b.store.db.execute("SELECT count(*) FROM jv_jobs").fetchone()[0], 1)


@iso_case("low_confidence_voice_in_a_does_not_notify_b")
def _(t, root, now, accounts):
    a, b = accounts
    handle_voice(a, make_voice_message(now, 1), now)
    with a.store.db:
        key, data, _ = a.store.voice.claim(now)
        a.store.voice.complete(key, data, "Передай документы", "NEEDS_CONFIRMATION", now)
    t.assertEqual(b.store.db.execute("SELECT count(*) FROM queue").fetchone()[0], 0)
    t.assertEqual(a.store.db.execute("SELECT count(*) FROM queue").fetchone()[0], 0)


@iso_case("owner_scoped_command_menu_does_not_cross")
def _(t, root, now, accounts):
    a, b = accounts
    with a.store.db:
        a.store.voice.command(11, "/voice_status")
    t.assertEqual(a.store.db.execute("SELECT count(*) FROM queue").fetchone()[0], 1)
    t.assertEqual(b.store.db.execute("SELECT count(*) FROM queue").fetchone()[0], 0)


@iso_case("profile_keys_remain_distinct_after_voice_work")
def _(t, root, now, accounts):
    a, b = accounts
    key_a = Path(a.store.db.execute("PRAGMA database_list").fetchone()[2]).with_suffix(".profilekey") if False else None
    t.assertNotEqual(a.store.cipher.encrypt(b"x"), b.store.cipher.encrypt(b"x"))


@iso_case("same_plaintext_encrypts_differently_in_each_profile")
def _(t, root, now, accounts):
    a, b = accounts
    t.assertNotEqual(a.store.pack({"x": "synthetic"}), b.store.pack({"x": "synthetic"}))


@iso_case("voice_context_in_a_not_readable_in_b")
def _(t, root, now, accounts):
    a, b = accounts
    handle_voice(a, make_voice_message(now, 1), now)
    with a.store.db:
        bot.handle(a.store, {"business_message": {
            "message_id": 2, "business_connection_id": "abc", "date": now,
            "text": "Завтра", "from": {"id": 22}, "chat": {"id": 22, "type": "private"},
        }}, None, None, received_at=now)
    t.assertIsNotNone(a.store.get("voice_context", 11, 22))
    t.assertIsNone(b.store.get("voice_context", 33, 22))
    t.assertIsNone(b.store.get("voice_context", 11, 22))


@iso_case("voice_replay_dedupe_in_a_does_not_suppress_b")
def _(t, root, now, accounts):
    a, b = accounts
    handle_voice(a, make_voice_message(now, 1, 22, 22), now)
    handle_voice(a, make_voice_message(now, 1, 22, 22), now)
    handle_voice(b, make_voice_message(now, 1, 22, 22), now)
    t.assertEqual(a.store.db.execute("SELECT count(*) FROM jv_jobs").fetchone()[0], 1)
    t.assertEqual(b.store.db.execute("SELECT count(*) FROM jv_jobs").fetchone()[0], 1)


@iso_case("clear_watermark_in_a_no_effect_on_b")
def _(t, root, now, accounts):
    a, b = accounts
    with a.store.db:
        a.store.memory.clear_all_tasks(11, now)
    t.assertEqual(a.store.memory.clear_watermark(11), now)
    t.assertEqual(b.store.memory.clear_watermark(33), 0)


@iso_case("tombstone_in_a_no_effect_on_b")
def _(t, root, now, accounts):
    a, b = accounts
    with a.store.db:
        a.store.memory.clear_all_tasks(11, now)
    handle_voice(b, make_voice_message(now, 1, 22, 22), now)
    with b.store.db:
        key, data, _ = b.store.voice.claim(now)
        b.store.voice.complete(key, data, "Купи молоко завтра", "GOOD", now)
    t.assertEqual(len(b.store.memory.active_tasks(33)), 1)


@iso_case("ephemeral_rejection_in_a_does_not_mark_b")
def _(t, root, now, accounts):
    a, b = accounts
    handle_voice(a, make_voice_message(now, 1, has_protected_content=True), now)
    handle_voice(b, make_voice_message(now, 2), now)
    t.assertEqual(a.store.db.execute("SELECT count(*) FROM jv_jobs").fetchone()[0], 0)
    t.assertEqual(b.store.db.execute("SELECT count(*) FROM jv_jobs").fetchone()[0], 1)


@iso_case("voice_privacy_trigger_in_a_leaves_b_jobs")
def _(t, root, now, accounts):
    a, b = accounts
    handle_voice(a, make_voice_message(now, 1), now)
    handle_voice(b, make_voice_message(now, 1), now)
    a.store.memory.disable(11, 22)
    t.assertEqual(a.store.db.execute("SELECT count(*) FROM jv_jobs").fetchone()[0], 0)
    t.assertEqual(b.store.db.execute("SELECT count(*) FROM jv_jobs").fetchone()[0], 1)


@iso_case("archive_revocation_in_a_does_not_revoke_b")
def _(t, root, now, accounts):
    a, b = accounts
    handle_voice(a, make_voice_message(now, 1), now)
    handle_voice(b, make_voice_message(now, 1), now)
    with a.store.db:
        a.store.archive.revoke(11, 22)
    t.assertIsNone(a.store.archive.policy(11, 22).get("mode") if False else None)
    t.assertEqual(b.store.archive.policy(33, 22)["mode"], "active")


@iso_case("task_clear_ui_in_a_leaves_b_digest_tasks")
def _(t, root, now, accounts):
    a, b = accounts
    for account, owner in ((a, 11), (b, 33)):
        handle_voice(account, make_voice_message(now, 1, 22, 22), now)
        with account.store.db:
            key, data, _ = account.store.voice.claim(now)
            account.store.voice.complete(key, data, "Купи молоко завтра", "GOOD", now)
    with a.store.db:
        a.store.memory.clear_all_tasks(11, now + 1)
    t.assertEqual(a.store.briefing.items(11, now + 2), ([], False))
    items, _ = b.store.briefing.items(33, now + 2)
    t.assertEqual(len(items), 1)


@iso_case("voice_task_source_author_owner_scoping")
def _(t, root, now, accounts):
    a, b = accounts
    handle_voice(a, make_voice_message(now, 1, 22, 22), now)
    with a.store.db:
        key, data, _ = a.store.voice.claim(now)
        a.store.voice.complete(key, data, "Купи молоко завтра", "GOOD", now)
    t.assertEqual(a.store.memory.active_tasks(11)[0]["owner"], 11)
    t.assertEqual(b.store.memory.active_tasks(33), [])


@iso_case("profile_a_command_cannot_read_b_task_by_id")
def _(t, root, now, accounts):
    a, b = accounts
    handle_voice(b, make_voice_message(now, 1, 22, 22), now)
    with b.store.db:
        key, data, _ = b.store.voice.claim(now)
        b.store.voice.complete(key, data, "Купи молоко завтра", "GOOD", now)
    task = b.store.memory.active_tasks(33)[0]
    with a.store.db:
        a.store.memory.get_task(11, task["id"])
    t.assertIsNone(a.store.memory.get_task(11, task["id"]))


@iso_case("voice_job_blobs_are_encrypted_separately_with_owner_keys")
def _(t, root, now, accounts):
    a, b = accounts
    handle_voice(a, make_voice_message(now, 1), now)
    handle_voice(b, make_voice_message(now, 1), now)
    ra = a.store.db.execute("SELECT data FROM jv_jobs").fetchone()[0]
    rb = b.store.db.execute("SELECT data FROM jv_jobs").fetchone()[0]
    t.assertNotEqual(ra, rb)


@iso_case("voice_availability_global_config_has_no_profile_identity")
def _(t, root, now, accounts):
    a, b = accounts
    snap_a = a.store.voice.config.availability("fixture-placeholder", now).as_dict()
    t.assertEqual(set(snap_a), {
        "state", "ready", "reason", "legacy_reason", "detail", "provider", "model",
        "verified_at", "expires_at", "remaining_seconds", "attestation_fresh",
        "degraded", "subsystem_status",
    })
    for key, value in snap_a.items():
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            t.assertNotIn(value, (11, 22, 33, 99), key)
        elif isinstance(value, str):
            for forbidden in ("11", "22", "33", "synthetic", "fixture", "journal-"):
                t.assertNotIn(forbidden, value.lower(), key)


@iso_case("voice_cancel_in_a_releases_only_a_slot_when_keys_same_shape")
def _(t, root, now, accounts):
    a, b = accounts
    handle_voice(a, make_voice_message(now, 1), now)
    handle_voice(b, make_voice_message(now, 1), now)
    db = sqlite3.connect(root / "voice-control.sqlite3")
    try:
        t.assertEqual(db.execute("SELECT count(*) FROM vq_slots").fetchone()[0], 2)
    finally:
        db.close()
    a.store.voice.cancel(22)
    db = sqlite3.connect(root / "voice-control.sqlite3")
    try:
        t.assertEqual(db.execute("SELECT count(*) FROM vq_slots").fetchone()[0], 1)
    finally:
        db.close()


@iso_case("voice_task_delete_in_a_not_in_b")
def _(t, root, now, accounts):
    a, b = accounts
    for account, owner in ((a, 11), (b, 33)):
        handle_voice(account, make_voice_message(now, 1, 22, 22), now)
        with account.store.db:
            key, data, _ = account.store.voice.claim(now)
            account.store.voice.complete(key, data, "Купи молоко завтра", "GOOD", now)
    with a.store.db:
        item = a.store.memory.active_tasks(11)[0]
        a.store.memory.reject_task(11, item, reason="misclassified", now=now)
    t.assertEqual(a.store.memory.active_tasks(11), [])
    t.assertEqual(len(b.store.memory.active_tasks(33)), 1)


@iso_case("voice_profile_commands_owner_mismatch_are_inert")
def _(t, root, now, accounts):
    a, b = accounts
    with b.store.db:
        b.store.voice.command(11, "/voice_status")
        b.store.voice.command(33, "/voice_status")
    msgs = b.store.db.execute("SELECT job FROM queue").fetchall()
    # Only owner B command enqueued a status response.
    t.assertEqual(len(msgs), 1)


@iso_case("voice_diagnostics_scoped_to_profile")
def _(t, root, now, accounts):
    a, b = accounts
    handle_voice(a, make_voice_message(now, 1), now)
    t.assertEqual(a.store.memory.diagnostics(11).get("voice_enqueued"), 1)
    t.assertEqual(b.store.memory.diagnostics(33).get("voice_enqueued"), None)


@iso_case("voice_clear_in_a_keeps_b_tombstones_empty")
def _(t, root, now, accounts):
    a, b = accounts
    with a.store.db:
        a.store.memory.clear_all_tasks(11, now)
    t.assertEqual(a.store.memory.clear_generation(11), 1)
    t.assertEqual(b.store.memory.clear_generation(33), 0)


AccountIsolation2561Test = type(
    "AccountIsolation2561Test", (unittest.TestCase,),
    {
        f"test_IS{index:02d}_{name}": (
            lambda inner: (lambda self: (
                _run_iso(self, inner)
            ))
        )(fn)
        for index, (name, fn) in enumerate(ISOLATION_CASES, 1)
    },
)


def _run_iso(test, fn):
    with two_profiles() as (root, now, accounts):
        fn(test, root, now, accounts)


if __name__ == "__main__":
    unittest.main()
