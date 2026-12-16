"""Task Manager State Consistency QA (TMSC-01..TMSC-25) for 2.5.6.1 RC.

Reproduces the 2.5.6 RC production defect where completed/cancelled history
rows remained visible in «Массовые действия» after the active list was cleared,
and verifies the single authoritative active-task source across every surface.
Synthetic encrypted profiles only; no production data.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import os
import sys
import sqlite3
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if os.name == "nt":
    from qa.local_qa_2511 import windows_import_compat
    windows_import_compat()

from cryptography.fernet import Fernet
from qa.benchmark_reminders_256 import RuntimeFixture
from qa.clear_scenarios_256 import (
    active_tasks,
    callback,
    command,
    find_button,
    jobs,
    plant_legacy,
    tasks_all,
)
import bot_22_experimental as bot
from journal_renderer import task_manager


def make_fixture(now=None):
    return RuntimeFixture(now=int(time.time() if now is None else now))


def click(fixture, label, qid="q-tmsc"):
    payload = None
    for method, item in jobs(fixture):
        if method in ("sendMessage", "editMessageText"):
            payload = item
    if payload is None:
        raise AssertionError("no visible card for " + label)
    data = find_button(payload, label)
    fixture.clear_queue()
    callback(fixture, data, qid)
    return [p for m, p in jobs(fixture) if m in ("sendMessage", "editMessageText")][-1]


def click_data(fixture, data, qid="q-tmsc"):
    fixture.clear_queue()
    callback(fixture, data, qid)
    messages = [p for m, p in jobs(fixture) if m in ("sendMessage", "editMessageText")]
    acks = [p for m, p in jobs(fixture) if m == "answerCallbackQuery"]
    return (messages[-1] if messages else None), (acks[-1] if acks else {})


def open_tasks(fixture, text="/tasks", mid=50):
    fixture.clear_queue()
    command(fixture, text, mid=mid)
    return [p for m, p in jobs(fixture) if m == "sendMessage"][-1]


def card_text(payload):
    return payload.get("text", "") if payload else ""


def labels(payload):
    return [
        item.get("text", "")
        for row in (payload or {}).get("reply_markup", {}).get("inline_keyboard", [])
        for item in row
    ]


def plant(fixture, count, *, prefix="Задача", chat=1, base=1000):
    for i in range(count):
        plant_legacy(
            fixture, chat, f"{base + i:012x}", f"{prefix} {i + 1}",
            mid=base + i + 1, status="SCHEDULED",
            due=fixture.now + 3600 + i, created=fixture.now - 3600,
            role="peer", assignee="owner",
        )


def clear_via_ui(fixture):
    command(fixture, "/tasks_clear", mid=700)
    confirm_card = [p for m, p in jobs(fixture) if m in ("sendMessage", "editMessageText")][-1]
    data = find_button(confirm_card, "Очистить все задачи")
    fixture.clear_queue()
    callback(fixture, data, "q-clear")
    acks = [p for m, p in jobs(fixture) if m == "answerCallbackQuery"]
    return (acks[-1] if acks else {})


def assert_active_views_empty(test, fixture):
    test.assertEqual(fixture.store.memory.active_tasks(fixture.store.get("owner")), [])
    test.assertEqual(active_tasks(fixture), [])
    tasks_card = open_tasks(fixture, "/tasks", mid=801)
    for expected in ("Активных: 0", "Пока нет задач."):
        test.assertIn(expected, card_text(tasks_card))
    fixture.clear_queue()
    callback(fixture, find_button(tasks_card, "Массовые действия"), "q-bulk")
    bulk = [p for m, p in jobs(fixture) if m == "editMessageText"][-1]
    test.assertIn("Нет активных задач для массовых действий.", card_text(bulk))
    test.assertNotIn("Задача · 1", " ".join(labels(bulk)))
    tests_card = open_tasks(fixture, "/tasks", mid=802)
    fixture.clear_queue()
    callback(fixture, find_button(tests_card, "Помощник очистки"), "q-clean")
    clean = [p for m, p in jobs(fixture) if m == "editMessageText"][-1]
    test.assertIn("Помощник очистки", card_text(clean))
    test.assertNotIn("Это не задача", " ".join(labels(clean)))


class TaskManagerConsistencyTest(unittest.TestCase):
    def setUp(self):
        self.fixture = make_fixture()
        self.addCleanup(self.fixture.close)

    # TMSC-00: the exact production defect reproduced with completed history.
    def test_TMSC_00_original_bulk_actions_defect_after_clear(self):
        f = self.fixture
        plant(f, 3)
        f.send(1, "Проверь сервер завтра", "peer", mid=9001)
        # Complete one task so it remains as history with active=0.
        done = f.store.memory.rows(11, 1)
        task = next(t for t in done if "Проверь сервер" in t["body"])
        with f.store.db:
            f.store.memory.update_task(task, status="COMPLETED", notify=False)
        # Uses only APIs present in 2.5.6 RC so this regression fails on the
        # original version because of the defect itself, not a missing helper.
        self.assertGreaterEqual(len(active_tasks(f)), 3)
        self.assertTrue(any(t["status"] == "COMPLETED" for t in tasks_all(f)))
        ack = clear_via_ui(f)
        self.assertIn("Очищено задач:", ack.get("text", ""))
        self.assertEqual(active_tasks(f), [])
        # Main screen shows active 0 and history stays in storage.
        card = open_tasks(f)
        self.assertIn("Активных: 0", card_text(card))
        fixture_hist = [t for t in tasks_all(f) if t["status"] == "COMPLETED"]
        self.assertEqual(len(fixture_hist), 1)
        # The production defect: old bulk view showed completed history.
        f.clear_queue()
        callback(f, find_button(card, "Массовые действия"), "q-bulk")
        bulk = [p for m, p in jobs(f) if m == "editMessageText"][-1]
        self.assertIn("Нет активных задач для массовых действий.", card_text(bulk))
        self.assertNotIn("Проверь сервер", card_text(bulk))
        self.assertNotIn("Задача · 1", " ".join(labels(bulk)))
        cleanup = open_tasks(f)
        f.clear_queue()
        callback(f, find_button(cleanup, "Помощник очистки"), "q-clean")
        clean = [p for m, p in jobs(f) if m == "editMessageText"][-1]
        self.assertIn("Нет активных задач для очистки.", card_text(clean))

    def test_TMSC_01_clear_one_task_all_views_empty(self):
        f = self.fixture
        plant(f, 1)
        clear_via_ui(f)
        assert_active_views_empty(self, f)
        for text in ("/reminders", "/tasks", "/briefing"):
            f.clear_queue()
            command(f, text, mid=810)
            self.assertTrue(all("Задача 1" not in card_text(p) for m, p in jobs(f)))

    def test_TMSC_02_clear_10_tasks_bulk_empty(self):
        f = self.fixture
        plant(f, 10)
        clear_via_ui(f)
        assert_active_views_empty(self, f)

    def test_TMSC_03_clear_100_tasks_counter_consistency(self):
        f = self.fixture
        plant(f, 100)
        self.assertEqual(len(f.store.memory.active_tasks(11)), 100)
        ack = clear_via_ui(f)
        self.assertIn("Очищено задач: 100.", ack.get("text", ""))
        self.assertEqual(f.store.memory.active_tasks(11), [])
        self.assertEqual(f.store.memory.pending(11), [])
        self.assertEqual(f.store.db.execute("SELECT count(*) FROM jm_tasks WHERE active=1").fetchone()[0], 0)
        card = open_tasks(f)
        self.assertIn("Активных: 0", card_text(card))
        self.assertIn("Сегодня: 0", card_text(card))
        self.assertIn("Просрочено: 0", card_text(card))

    def test_TMSC_04_clear_1000_tasks_consistent(self):
        f = self.fixture
        plant(f, 1000)
        clear_via_ui(f)
        self.assertEqual(f.store.memory.active_tasks(11), [])
        self.assertEqual(f.store.db.execute("SELECT count(*) FROM jm_tasks WHERE active=1").fetchone()[0], 0)
        bulk_card = open_tasks(f)
        f.clear_queue()
        callback(f, find_button(bulk_card, "Массовые действия"), "q-bulk")
        self.assertIn("Нет активных задач для массовых действий.", card_text([p for m, p in jobs(f) if m == "editMessageText"][-1]))

    def test_TMSC_05_clear_empty_list(self):
        f = self.fixture
        command(f, "/tasks_clear", mid=1)
        confirm = [p for m, p in jobs(f) if m in ("sendMessage", "editMessageText")][-1]
        f.clear_queue()
        callback(f, find_button(confirm, "Очистить все задачи"), "q-empty")
        ack = [p for m, p in jobs(f) if m == "answerCallbackQuery"][-1]
        self.assertIn("Очищено задач: 0.", ack.get("text", ""))
        assert_active_views_empty(self, f)

    def test_TMSC_06_cancel_clear_keeps_tasks(self):
        f = self.fixture
        plant(f, 3)
        command(f, "/tasks_clear", mid=1)
        confirm = [p for m, p in jobs(f) if m in ("sendMessage", "editMessageText")][-1]
        f.clear_queue()
        callback(f, find_button(confirm, "Отмена"), "q-cancel")
        self.assertEqual(len(f.store.memory.active_tasks(11)), 3)
        self.assertEqual(f.store.memory.clear_generation(11), 0)

    def test_TMSC_07_repeat_clear_is_safe_and_consistent(self):
        f = self.fixture
        plant(f, 2)
        clear_via_ui(f)
        first_gen = f.store.memory.clear_generation(11)
        card = open_tasks(f)
        f.clear_queue()
        callback(f, find_button(card, "Очистить все задачи"), "q-ask2")
        confirm = [p for m, p in jobs(f) if m == "editMessageText"][-1]
        f.clear_queue()
        callback(f, find_button(confirm, "Очистить все задачи"), "q-yes2")
        ack = [p for m, p in jobs(f) if m == "answerCallbackQuery"][-1]
        self.assertIn("Очищено задач: 0.", ack.get("text", ""))
        self.assertGreaterEqual(f.store.memory.clear_generation(11), first_gen)
        self.assertEqual(f.store.memory.active_tasks(11), [])
        assert_active_views_empty(self, f)

    def test_TMSC_08_open_bulk_after_clear_no_old_tasks(self):
        f = self.fixture
        plant(f, 5)
        clear_via_ui(f)
        card = open_tasks(f)
        f.clear_queue()
        callback(f, find_button(card, "Массовые действия"), "q-bulk")
        bulk = [p for m, p in jobs(f) if m == "editMessageText"][-1]
        self.assertIn("Нет активных задач для массовых действий.", card_text(bulk))
        self.assertEqual(labels(bulk), ["Назад"])

    def test_TMSC_09_cleanup_assistant_after_clear_no_candidates(self):
        f = self.fixture
        plant_legacy(f, 1, "0000000000a1", "Дай ссылку")
        plant(f, 2)
        clear_via_ui(f)
        card = open_tasks(f)
        f.clear_queue()
        callback(f, find_button(card, "Помощник очистки"), "q-clean")
        clean = [p for m, p in jobs(f) if m == "editMessageText"][-1]
        self.assertIn("Нет активных задач для очистки.", card_text(clean))
        self.assertEqual(labels(clean), ["Назад"])
        self.assertEqual(f.store.memory.cleanup_candidates(11, f.now + 5), [])

    def test_TMSC_10_search_and_commands_do_not_expose_cleared_tasks(self):
        f = self.fixture
        plant(f, 2)
        ids = [t["id"] for t in f.store.memory.active_tasks(11)]
        clear_via_ui(f)
        self.assertEqual(f.store.memory.get_task(11, ids[0]), None)
        for text in (f"/task_done {ids[0]}", f"/task_cancel {ids[0]}", f"/task_delete {ids[0]}"):
            f.clear_queue()
            command(f, text, mid=820)
            messages = [card_text(p) for m, p in jobs(f)]
            self.assertTrue(any("недоступна" in m.lower() or "не активна" in m.lower() for m in messages), messages)
        self.assertEqual(f.store.memory.active_tasks(11), [])

    def test_TMSC_11_old_task_button_acknowledges_inactive_without_restore(self):
        f = self.fixture
        plant(f, 1)
        task = f.store.memory.active_tasks(11)[0]
        clear_via_ui(f)
        f.clear_queue()
        callback(f, f"jm:done:{task['id']}:{task['revision']}", "q-old-jm")
        ack = [p for m, p in jobs(f) if m == "answerCallbackQuery"][-1]
        self.assertEqual(ack.get("text"), "Эта задача больше не активна.")
        self.assertEqual(f.store.memory.active_tasks(11), [])
        self.assertEqual(f.store.db.execute("SELECT count(*) FROM queue WHERE id IN (SELECT id FROM jm_delivery)").fetchone()[0], 0)
        # UI old task card button (mass clear removes server task).
        card = open_tasks(f)
        f.clear_queue()
        callback(f, find_button(card, "Массовые действия"), "q-bulk")
        bulk = [p for m, p in jobs(f) if m == "editMessageText"][-1]
        stale = "ju:" + "0" * 12 + ":0:done." + task["id"] + ".1"
        msg, ack = click_data(f, stale, "q-old-ju")
        self.assertEqual(ack.get("text"), "Карточка устарела или недоступна. /tasks")
        self.assertEqual(f.store.memory.active_tasks(11), [])

    def test_TMSC_12_restart_keeps_cleared_tasks_absent_and_history(self):
        f = self.fixture
        plant(f, 4)
        history = plant_legacy(f, 1, "0000000000b1", "Старая выполненная", status="COMPLETED")
        clear_via_ui(f)
        f.clear_queue()
        path, key = f.path, f.key
        f.account.close()
        f.account = bot.open_profile(path, key)
        f.store = f.account.store
        self.assertEqual(f.store.memory.active_tasks(11), [])
        self.assertIn(history["id"], {t["id"] for t in tasks_all(f)})
        bulk_card = open_tasks(f)
        f.clear_queue()
        callback(f, find_button(bulk_card, "Массовые действия"), "q-bulk")
        self.assertIn("Нет активных задач для массовых действий.", card_text([p for m, p in jobs(f) if m == "editMessageText"][-1]))

    def test_TMSC_13_replay_old_event_does_not_restore_task(self):
        f = self.fixture
        stamp = f.now
        f.send(1, "Купи молоко", "peer", mid=1, stamp=stamp)
        clear_via_ui(f)
        f.clear_queue()
        f.send(1, "Купи молоко", "peer", mid=1, stamp=stamp)
        f.send(1, "Купи молоко", "peer", mid=2, stamp=stamp)
        self.assertEqual(f.store.memory.active_tasks(11), [])
        self.assertEqual(active_tasks(f), [])

    def test_TMSC_14_new_task_after_clear_visible_and_history_safe(self):
        f = self.fixture
        plant(f, 2)
        history = plant_legacy(f, 1, "0000000000c1", "Старое выполненное", status="CANCELLED")
        clear_via_ui(f)
        watermark = f.store.memory.clear_watermark(11)
        f.clear_queue()
        f.send(1, "Проверь сервер завтра", "peer", mid=500001, stamp=watermark + 1)
        rows = f.store.memory.active_tasks(11)
        self.assertEqual(len(rows), 1)
        self.assertIn("Проверь сервер", rows[0]["body"])
        card = open_tasks(f)
        self.assertIn("Проверь сервер", card_text(card))
        self.assertNotIn("Задача 1", card_text(card))
        self.assertIn(history["id"], {t["id"] for t in tasks_all(f)})

    def test_TMSC_15_clear_with_active_queue_cancels_reminders(self):
        f = self.fixture
        plant(f, 5)
        f.send(1, "Проверь сервер через минуту", "peer", mid=99)
        self.assertGreater(f.store.db.execute("SELECT count(*) FROM queue").fetchone()[0], 0)
        clear_via_ui(f)
        f.clear_queue()
        with f.store.db:
            f.store.memory.step(f.now + 10)
            f.store.memory.step(f.now + 120)
        self.assertEqual(jobs(f), [])
        self.assertEqual(f.store.db.execute("SELECT count(*) FROM jm_delivery").fetchone()[0], 0)

    def test_TMSC_16_boundary_and_concurrent_new_task_distinction(self):
        f = self.fixture
        f.send(1, "Купи молоко", "peer", mid=1, stamp=f.now - 10)
        clear_via_ui(f)
        watermark = f.store.memory.clear_watermark(11)
        f.clear_queue()
        # old timestamp is blocked, post-watermark timestamp is accepted.
        f.send(1, "Старая задача", "peer", mid=2, stamp=watermark - 1)
        self.assertEqual(f.store.memory.active_tasks(11), [])
        f.send(1, "Проверь сервер завтра", "peer", mid=3, stamp=watermark + 1)
        rows_new = f.store.memory.active_tasks(11)
        self.assertEqual(len(rows_new), 1)
        self.assertIn("Проверь сервер", rows_new[0]["body"])
        # Concurrent operations in independent profile connections remain serialized.
        errors = []
        path, key = f.path, f.key
        def worker():
            account = None
            try:
                account = bot.open_profile(path, key)
                with account.store.db:
                    account.store.memory.clear_all_tasks(11, int(time.time()))
            except Exception as exc:  # pragma: no cover
                errors.append(exc)
            finally:
                if account is not None:
                    account.close()
        threads = [threading.Thread(target=worker) for _ in range(2)]
        for thread in threads: thread.start()
        for thread in threads: thread.join()
        self.assertEqual(errors, [])
        self.assertEqual(f.store.memory.active_tasks(11), [])

    def test_TMSC_17_two_profiles_are_isolated(self):
        f = self.fixture
        other = make_fixture()
        self.addCleanup(other.close)
        plant(f, 2)
        plant(other, 2, prefix="Другой", base=2000)
        clear_via_ui(f)
        self.assertEqual(f.store.memory.active_tasks(11), [])
        self.assertEqual(len(other.store.memory.active_tasks(11)), 2)
        self.assertIsNone(other.store.memory.get_task(11, "0000000003e9"))
        other_card = open_tasks(other)
        self.assertEqual(len(other.store.memory.active_tasks(11)), 2)
        self.assertIn("Другой 1", card_text(other_card))

    def test_TMSC_18_morning_digest_has_no_cleared_tasks(self):
        f = self.fixture
        plant(f, 2)
        clear_via_ui(f)
        with patch.dict(os.environ, {"JOURNAL_MORNING_BRIEFING": "1"}):
            items, _ = f.store.briefing.items(11, f.now + 10)
            self.assertEqual(items, [])
            card = f.store.briefing.render(11, f.now + 10, preview=True)
            self.assertIsNotNone(card)
            self.assertNotIn("Задача 1", card.text)
            self.assertNotIn("Задача 2", card.text)

    def test_TMSC_19_morning_greeting_preserved_after_clear(self):
        f = self.fixture
        with f.store.db:
            f.store.put({
                "enabled": True, "time": "07:00", "timezone": "Europe/Moscow",
                "days": list(range(7)), "send_empty": True, "late_minutes": 180,
                "revision": 2,
            }, "briefing_settings", 11)
        plant(f, 2)
        clear_via_ui(f)
        with patch.dict(os.environ, {"JOURNAL_MORNING_BRIEFING": "1"}):
            card = f.store.briefing.render(11, f.now + 10, preview=True)
            self.assertIsNotNone(card)
            self.assertIn("Доброе утро", card.text)
            self.assertIn("Невыполненных задач нет", card.text)

    def test_TMSC_20_archive_and_settings_preserved(self):
        f = self.fixture
        with f.store.db:
            f.store.put({"mode": "watch", "session": "synthetic"}, "story_state", 11)
            f.store.put({"consent_status": "GRANTED"}, "story_consent", 11)
            f.store.put("Asia/Yekaterinburg", "memory_timezone", 11)
            f.store.put([100, 24], "memory_context", 11, 1)
            f.store.put("compact", "notification_display_mode", 11)
        f.send(1, "Архивное сообщение", "peer", mid=1)
        before = (
            f.store.db.execute("SELECT count(*) FROM ja_messages").fetchone()[0],
            f.store.db.execute("SELECT count(*) FROM ja_versions").fetchone()[0],
            f.store.get("story_state", 11),
            f.store.get("story_consent", 11),
            f.store.get("memory_timezone", 11),
            f.store.get("memory_context", 11, 1),
            f.store.get("notification_display_mode", 11),
        )
        plant(f, 2)
        clear_via_ui(f)
        after = (
            f.store.db.execute("SELECT count(*) FROM ja_messages").fetchone()[0],
            f.store.db.execute("SELECT count(*) FROM ja_versions").fetchone()[0],
            f.store.get("story_state", 11),
            f.store.get("story_consent", 11),
            f.store.get("memory_timezone", 11),
            f.store.get("memory_context", 11, 1),
            f.store.get("notification_display_mode", 11),
        )
        self.assertEqual(before, after)

    def test_TMSC_21_legacy_memory_does_not_restore_old_tasks(self):
        f = self.fixture
        stamp = f.now
        f.send(1, "Купи молоко", "peer", mid=1, stamp=stamp)
        clear_via_ui(f)
        from journal_memory import LegacyMemory
        policy = f.store.archive.policy(11, 1)
        message = {
            "message_id": 1, "business_connection_id": "abc", "date": stamp,
            "text": "Купи молоко", "from": {"id": 1}, "chat": {"id": 1, "type": "private"},
        }
        LegacyMemory(f.store, f.store.archive, bot.format_time).observe(11, message, policy, f.now + 5)
        self.assertEqual(f.store.memory.active_tasks(11), [])
        self.assertEqual(f.store.memory.pending(11), [])
        self.assertIsNone(f.store.get("memory_pending", 11))

    def test_TMSC_22_pagination_state_reset_after_clear(self):
        f = self.fixture
        plant(f, 12)
        card = task_manager(
            f.store.memory.active_tasks(11), view="all", page=2, zone="Europe/Moscow",
            now=f.now, callback=lambda a: a,
        )
        self.assertGreater(card.pages, 1)
        clear_via_ui(f)
        self.assertEqual(f.store.memory.active_tasks(11), [])
        card2 = task_manager(
            f.store.memory.active_tasks(11), view="all", page=2, zone="Europe/Moscow",
            now=f.now, callback=lambda a: a,
        )
        self.assertEqual(card2.pages, 1)
        self.assertIn("Пока нет задач.", card2.text)
        old = open_tasks(f)
        self.assertNotIn("Задача", card_text(old).split("Пока нет задач.")[0])

    def test_TMSC_23_open_bulk_state_updates_on_next_interaction(self):
        f = self.fixture
        plant(f, 3)
        card = open_tasks(f)
        f.clear_queue()
        callback(f, find_button(card, "Массовые действия"), "q-bulk")
        bulk = [p for m, p in jobs(f) if m == "editMessageText"][-1]
        # Select one, then clear through /tasks_clear; the old bulk state has selection.
        toggle = find_button(bulk, "Задача · 1")
        f.clear_queue()
        callback(f, toggle, "q-toggle")
        bulk2 = [p for m, p in jobs(f) if m == "editMessageText"][-1]
        self.assertIn("Выбрано: 1", card_text(bulk2))
        clear_via_ui(f)
        # Next interaction on the updated tasks card (bulk open) is consistent.
        new_card = open_tasks(f)
        f.clear_queue()
        callback(f, find_button(new_card, "Массовые действия"), "q-bulk-new")
        empty = [p for m, p in jobs(f) if m == "editMessageText"][-1]
        self.assertIn("Нет активных задач для массовых действий.", card_text(empty))

    def test_TMSC_24_transaction_error_rolls_back_and_no_false_success(self):
        f = self.fixture
        plant(f, 4)
        with f.store.db:
            f.store.db.execute(
                "CREATE TRIGGER fail_clear_test BEFORE DELETE ON jm_tasks "
                "WHEN (SELECT value FROM jm_meta WHERE name='fail_clear')=1 "
                "BEGIN SELECT RAISE(ABORT,'synthetic failure'); END"
            )
            f.store.db.execute("INSERT OR REPLACE INTO jm_meta VALUES ('fail_clear',1)")
        command(f, "/tasks_clear", mid=777)
        confirm = [p for m, p in jobs(f) if m in ("sendMessage", "editMessageText")][-1]
        data = find_button(confirm, "Очистить все задачи")
        f.clear_queue()
        callback(f, data, "q-fail")
        ack = [p for m, p in jobs(f) if m == "answerCallbackQuery"][-1]
        self.assertIn("Не удалось очистить задачи", ack.get("text", ""))
        self.assertNotIn("Очищено задач", ack.get("text", ""))
        self.assertEqual(len(f.store.memory.active_tasks(11)), 4)
        self.assertEqual(f.store.memory.clear_generation(11), 0)
        self.assertNotIn("Активные задачи очищены", repr(jobs(f)))

    def test_TMSC_25_reconciliation_migration_and_rollback_do_not_resurrect(self):
        f = self.fixture
        history = plant_legacy(f, 1, "0000000000d1", "Выполненная история", status="COMPLETED")
        plant(f, 3)
        clear_via_ui(f)
        watermark = f.store.memory.clear_watermark(11)
        result = f.store.memory.reconcile_task_state(11, f.now + 5)
        self.assertEqual(result["active"], 0)
        self.assertEqual(f.store.memory.clear_generation(11), 1)
        self.assertEqual(f.store.memory.clear_watermark(11), watermark)
        self.assertIn(history["id"], {t["id"] for t in tasks_all(f)})
        # New task after clear survives reconciliation and restart.
        f.clear_queue()
        f.send(1, "Проверь сервер завтра", "peer", mid=90001, stamp=watermark + 1)
        self.assertEqual(len(f.store.memory.active_tasks(11)), 1)
        path, key = f.path, f.key
        f.account.close()
        f.account = bot.open_profile(path, key)
        f.store = f.account.store
        self.assertEqual(len(f.store.memory.active_tasks(11)), 1)
        self.assertEqual(f.store.memory.clear_generation(11), 1)
        # Old replay is still blocked after reconcile/reopen.
        f.clear_queue()
        f.send(1, "Купи молоко", "peer", mid=1001, stamp=watermark - 5)
        self.assertEqual(len(f.store.memory.active_tasks(11)), 1)


if __name__ == "__main__":
    unittest.main()
