"""2.4.4 semantic, lifecycle, isolation and menu regressions, synthetic data only."""

import asyncio
import json
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
from dataclasses import asdict
from datetime import datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo
from cryptography.fernet import Fernet
import bot_22_experimental as bot
from journal_nlp import classify, temporal, morphology, normalize
from journal_commands import COMMANDS, REGISTRY, help_text, menu, CommandMenu
from journal_accounts import Accounts


class NLPTest(unittest.TestCase):
    def test_unknown_imperatives_not_a_fixed_list(self):
        for word in (
            "Перепаяй",
            "Прополощи",
            "Отформатируй",
            "Распечатай",
            "Согласуй",
            "Разберись",
            "Созвонись",
            "Созвонитесь",
        ):
            with self.subTest(word=word):
                self.assertEqual(classify(word + " деталь", "peer").assignee, "owner")
        self.assertTrue(any(p[2] == "impr" for p in morphology("сделайте")))

    def test_numeric_and_past_ambiguity_is_not_an_instruction(self):
        for text in ("У меня три кота", "Мы пришли в музей", "Вы пришли на встречу"):
            self.assertNotEqual(classify(text, "peer").decision, "create", text)
        self.assertEqual(classify("Пришли документы", "peer").decision, "create")

    def test_required_positive_examples_and_owner_resolution(self):
        for text in (
            "Сделай презентацию завтра",
            "Купи молоко",
            "Позвони мне вечером",
            "Сможешь отправить файл завтра?",
            "Не забудь оплатить интернет",
            "Будь добр, забери заказ",
            "Пж не забудь скинуть файл",
            "Глянь репу",
            "Чекни сервер",
            "Закинь доки",
            "Отпиши ему",
        ):
            with self.subTest(text=text):
                self.assertEqual(classify(text, "peer").decision, "create")
        self.assertEqual(
            classify("Я завтра отправлю документы", "owner").decision, "create"
        )
        self.assertEqual(
            classify("Я завтра отправлю документы", "peer").decision, "ignore"
        )
        self.assertEqual(classify("Отправь мне документы", "owner").decision, "ignore")
        self.assertEqual(
            classify("Давай завтра созвонимся", "peer").decision, "suggest"
        )

    def test_polite_conditional_requests_preserve_assignee_and_case(self):
        phrases = (
            "Не мог бы ты передать документы?",
            "Не могла бы ты прислать файл?",
            "Не могли бы вы проверить сервер?",
            "Ты не мог бы передать документы?",
            "Мог бы ты передать документы?",
        )
        for text in phrases:
            for variant in (text, text.lower(), text.upper(), text.swapcase()):
                with self.subTest(text=variant):
                    decision = classify(variant, "peer")
                    self.assertEqual(
                        (decision.intent, decision.assignee, decision.decision),
                        ("request", "owner", "create"),
                    )
                    self.assertEqual(classify(variant, "owner").decision, "ignore")

    def test_future_second_person_requests_are_morphological(self):
        for text in (
            "Оплатишь интернет завтра?",
            "Ты оплатишь интернет завтра?",
            "Распечатаешь договор?",
            "Перепаяешь разъём?",
            "Проверите настройки сервера?",
            "Пришлёшь мне документы?",
            "Позвонишь мне вечером?",
        ):
            for variant in (text, text.lower(), text.upper(), text.swapcase()):
                with self.subTest(text=variant):
                    decision = classify(variant, "peer")
                    self.assertEqual(
                        (decision.intent, decision.assignee, decision.decision),
                        ("request", "owner", "create"),
                    )
                    self.assertEqual(classify(variant, "owner").decision, "ignore")

    def test_request_question_guards_keep_negation_and_other_people(self):
        for text in (
            "Не мог бы ты не передавать документы?",
            "Не могла бы ты не отправлять файл?",
            "Не оплатишь интернет завтра?",
            "Я не мог бы передать документы?",
            "Не мог бы он передать документы?",
            "Он вчера не мог бы передать документы?",
            "Я завтра мог бы передать документы?",
            "Не мог бы Петя передать документы?",
            "Не мог бы твой брат передать документы?",
            "Он мог бы передать документы?",
            "Почему ты оплатишь интернет завтра?",
            "Когда ты оплатишь интернет?",
            "Ты оплатишь ли интернет?",
            "Он оплатит интернет завтра?",
            "Я оплачу интернет завтра?",
            "Ты завтра будешь дома?",
            "Ты узнаешь результат завтра?",
            "Ты уже оплатил интернет?",
            "Готово?",
            "Отменяем задачу?",
            "Я спросил: оплатишь интернет завтра?",
            "Если бы ты оплатил интернет завтра?",
            "Ты думаешь, оплатишь интернет завтра?",
        ):
            with self.subTest(text=text):
                self.assertNotEqual(classify(text, "peer").decision, "create")
        self.assertEqual(
            classify("Ты завтра поедешь в Москву?", "peer").decision, "suggest"
        )
        self.assertEqual(classify("Оплатишь?", "peer").decision, "suggest")

    def test_required_negative_examples(self):
        for text in (
            "Представь себе",
            "Скажи честно",
            "Не покупай молоко",
            "Я уже отправил отчёт",
            "Он должен отправить документ",
            "Я сказал ему: купи хлеб",
            "Забей, ничего делать не нужно",
            "Может быть, когда-нибудь сходим",
            "Если бы завтра сделали отчёт",
            "Сделай презентацию, шутка",
        ):
            with self.subTest(text=text):
                self.assertNotEqual(classify(text, "peer").decision, "create")

    def test_ambiguity_scores_and_bounded_normalization(self):
        self.assertLessEqual(len(normalize("А" * 5000)), 2000)
        self.assertEqual(normalize("Скинь пж доки"), "отправь пожалуйста документы")
        self.assertEqual(morphology("x" * 60), ())
        self.assertGreaterEqual(len(morphology("стали")), 2)
        self.assertLess(classify("Надо бы доделать проект", "peer").confidence, 0.9)

    def test_relative_numerals(self):
        for text, delta in [
            ("через минуту", 60),
            ("через пять минут", 300),
            ("через десять минут", 600),
            ("через полчаса", 1800),
            ("через час", 3600),
            ("через два часа", 7200),
            ("через неделю", 604800),
        ]:
            with self.subTest(text=text):
                self.assertEqual(temporal(text, 1796032800).due, 1796032800 + delta)
        self.assertIsNone(temporal("через несколько дней", 1796032800).due)

    def test_calendar_windows_not_exact_and_unknown_time(self):
        for text in (
            "сегодня",
            "завтра",
            "послезавтра",
            "в понедельник",
            "во вторник",
            "на выходных",
            "на следующей неделе",
            "до конца месяца",
            "в начале следующего месяца",
            "15 декабря",
            "завтра после обеда",
            "через два дня вечером",
        ):
            with self.subTest(text=text):
                self.assertIn(
                    temporal(text, 1796032800).precision,
                    ("day", "approximate", "unknown"),
                )
        for text in ("после пар", "после работы"):
            with self.subTest(text=text):
                self.assertEqual(temporal(text, 1796032800).precision, "unknown")
        # 2.5.7: colloquial bare work-day hours are supported («к шести» = 18:00).
        six = temporal("в пятницу к шести", 1796032800)
        self.assertEqual(six.precision, "deadline")
        self.assertEqual(datetime.fromtimestamp(six.due, ZoneInfo("Europe/Moscow")).hour, 18)
        self.assertEqual(temporal("к пяти вечера", 1796032800).precision, "deadline")
        self.assertEqual(
            temporal("сегодня после 18:00", 1796032800).precision, "interval"
        )

    def test_invalid_multiple_dates_dst_and_zones(self):
        for text in ("31.02.2027 в 18:00", "завтра в 25:00", "в 18:00 или 19:00"):
            with self.subTest(text=text):
                self.assertIn(
                    temporal(text, 1796032800).precision, ("invalid", "ambiguous")
                )
        stamp = int(
            datetime(2027, 3, 27, 10, tzinfo=ZoneInfo("Europe/Berlin")).timestamp()
        )
        self.assertEqual(
            temporal("завтра в 02:30", stamp, "Europe/Berlin").precision, "invalid"
        )
        a = temporal("завтра в 18:00", 1796032800, "Europe/Moscow")
        b = temporal("завтра в 18:00", 1796032800, "Asia/Yekaterinburg")
        self.assertEqual(a.due - b.due, 7200)


class MemoryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "profile.sqlite3"
        self.key = Fernet.generate_key()
        self.now = 1796032800
        self.clock = patch("time.time", side_effect=lambda: self.now)
        self.clock.start()
        self.addCleanup(self.clock.stop)
        self.open()
        self.addCleanup(lambda: self.account.close())
        with self.store.db:
            self.store.put(11, "owner")
            self.store.put(True, "conn", "abc")
            for chat in (22, 33):
                self.store.put(
                    {"mode": "active", "cid": "abc", "since": self.now - 1, "days": 30},
                    "ja_policy",
                    11,
                    chat,
                )
                self.store.put(self.now - 1, "memory_enabled", 11, chat)
        self.mid = 0

    def open(self):
        self.account = bot.open_profile(self.path, self.key)
        self.store = self.account.store
        self.memory = self.store.memory

    def send(
        self, text, sender=22, chat=22, kind="business_message", mid=None, **extra
    ):
        self.mid += 1
        payload = {
            "message_id": mid or self.mid,
            "business_connection_id": "abc",
            "date": self.now,
            "text": text,
            "from": {"id": sender},
            "chat": {"id": chat, "type": "private", "first_name": "Тестовый диалог"},
            **extra,
        }
        with self.store.db:
            bot.handle(self.store, {kind: payload}, None, None, received_at=self.now)
        return payload["message_id"]

    def command(self, text, owner=11):
        with self.store.db:
            bot.handle(
                self.store,
                {
                    "message": {
                        "chat": {"id": owner, "type": "private"},
                        "from": {"id": owner},
                        "text": text,
                    }
                },
                None,
                None,
            )

    def jobs(self):
        return [
            self.store.unpack(r[0])
            for r in self.store.db.execute("SELECT job FROM queue ORDER BY id")
        ]

    def clear(self):
        with self.store.db:
            self.store.db.execute("DELETE FROM queue")

    def tasks(self):
        return self.memory.rows(11)

    def test_undated_request_owner_commitment_and_peer_delegation(self):
        self.send("Купи молоко")
        self.send("Я завтра отправлю отчёт", sender=11)
        self.send("Я завтра отправлю документы")
        self.send("Отправь документы", sender=11)
        self.assertEqual(len(self.tasks()), 2)
        self.assertEqual(self.tasks()[0]["status"], "PENDING")
        self.assertIn("Тестовый диалог", self.jobs()[0][1]["text"])
        self.assertIn("Срок: не указан", self.jobs()[0][1]["text"])

    def test_question_requests_create_real_tasks_and_replay_once(self):
        first = self.send("Не мог бы ты передать документы?")
        second = self.send("Оплатишь интернет завтра?")
        self.send("Не мог бы ты передать документы?", mid=first)
        self.send("Оплатишь интернет завтра?", mid=second)
        self.send("Не мог бы ты передать документы?", sender=11)
        self.send("Оплатишь интернет завтра?", sender=11)
        tasks = self.tasks()
        self.assertEqual(len(tasks), 2)
        self.assertEqual([t["status"] for t in tasks], ["PENDING", "SCHEDULED"])
        self.assertTrue(
            all(t["intent"] == "request" and t["assignee"] == "owner" for t in tasks)
        )
        self.assertEqual(len(self.jobs()), 2)
        self.assertTrue(
            all("Источник: Тестовый диалог" in p["text"] for _, p in self.jobs())
        )
        self.account.close()
        self.open()
        self.assertEqual(len(self.tasks()), 2)

    def test_status_question_cannot_complete_or_cancel_existing_task(self):
        self.send("Оплатишь интернет завтра?")
        task = self.tasks()[0]
        self.clear()
        for sender in (11, 22):
            for text in ("Ты уже оплатил интернет?", "Отменяем задачу?", "Готово?"):
                self.send(text, sender=sender)
        self.assertEqual(self.tasks(), [task])
        self.assertEqual(self.jobs(), [])

    def test_new_source_edit_updates_and_replay_is_idempotent(self):
        mid = self.send("Подготовь презентацию завтра в 18:00")
        self.clear()
        self.send(
            "Подготовь презентацию завтра в 19:00",
            mid=mid,
            kind="edited_business_message",
            edit_date=self.now,
        )
        self.send(
            "Подготовь презентацию завтра в 19:00",
            mid=mid,
            kind="edited_business_message",
            edit_date=self.now,
        )
        self.assertEqual(len(self.tasks()), 1)
        self.assertTrue(self.tasks()[0]["temporal"]["label"].endswith("19:00"))
        # Same edit delivery does not generate duplicate queue records.
        self.assertEqual(
            len(self.jobs()), 2
        )  # One archive edit, one task deadline update.
        self.assertEqual(self.tasks()[0]["revision"], 2)

    def test_relative_edit_uses_edit_timestamp_not_original_date(self):
        sent = self.now
        mid = self.send("Позвони мне через час")
        self.now += 600
        self.send(
            "Позвони мне через два часа",
            mid=mid,
            kind="edited_business_message",
            date=sent,
            edit_date=self.now,
        )
        self.assertEqual(self.tasks()[0]["due"], self.now + 7200)

    def test_context_fragments_confirmation_single_task(self):
        self.send("Подготовь презентацию")
        self.send("Завтра")
        self.send("До пяти вечера")
        self.send("Хорошо", sender=11)
        [task] = self.tasks()
        self.assertEqual(task["status"], "SCHEDULED")
        self.assertIn("17:00", task["temporal"]["label"])
        self.assertEqual(len(task["related_ids"]), 4)
        self.assertEqual(len(self.jobs()), 1)

    def test_context_move_and_cancellation(self):
        self.send("Скинь отчёт завтра")
        self.send("Хотя нет, лучше в четверг")
        self.assertEqual(len(self.tasks()), 1)
        self.send("Отбой, уже забрали")
        self.assertEqual(self.tasks()[0]["status"], "CANCELLED")
        self.assertNotIn("Напоминание создано", repr(self.jobs()))

    def test_unrelated_named_completion_and_cancel_do_not_change_task(self):
        self.send("Купи молоко")
        self.send("Я уже отправил отчёт", sender=11)
        self.send("Отбой, кофе не нужно")
        self.assertEqual(self.tasks()[0]["status"], "PENDING")
        self.send("Отбой")
        self.assertEqual(self.tasks()[0]["status"], "CANCELLED")

    def test_context_does_not_cross_dialogs(self):
        self.send("Купи молоко")
        self.send("Завтра", sender=33, chat=33)
        self.assertIsNone(self.tasks()[0]["due"])

    def test_context_window_counts_unrelated_messages(self):
        self.command("/memory_context 22 2 1")
        self.send("Купи молоко")
        for _ in range(3):
            self.send("Как дела?")
        self.send("Завтра")
        self.assertIsNone(self.tasks()[0]["due"])

    def test_reply_cannot_confirm_peer_or_third_party_commitment(self):
        for text in (
            "Я завтра в 18:00 отправлю отчёт",
            "Он должен завтра в 18:00 отправить отчёт",
        ):
            source = {
                "chat": {"id": 22, "type": "private"},
                "from": {"id": 22},
                "date": self.now,
                "message_id": 99,
                "text": text,
            }
            self.send("Да, договорились", sender=11, reply_to_message=source)
        self.assertEqual(self.tasks(), [])

    def test_complete_cancel_confirm_due_edit_and_terminal_replay(self):
        mid = self.send("Купи молоко")
        [task] = self.tasks()
        self.command("/task_edit " + task["id"] + " Купи хлеб")
        self.command("/task_due " + task["id"] + " завтра в 18:00")
        self.assertEqual(self.tasks()[0]["status"], "SCHEDULED")
        self.command("/task_done " + task["id"])
        self.send("Купи молоко", mid=mid)
        self.assertEqual(len(self.tasks()), 1)
        self.assertEqual(self.tasks()[0]["status"], "COMPLETED")
        self.send("Давай созвонимся завтра в 18:00")
        task = self.tasks()[-1]
        self.assertEqual(task["status"], "NEEDS_CONFIRMATION")
        self.command("/task_confirm " + task["id"])
        self.assertEqual(self.tasks()[-1]["status"], "SCHEDULED")
        self.command("/task_cancel " + task["id"])
        self.assertEqual(self.tasks()[-1]["status"], "CANCELLED")

    def test_restart_and_due_once_keeps_actionable_task(self):
        self.send("Позвони мне через минуту")
        self.clear()
        self.account.close()
        self.open()
        self.now += 60
        self.memory.step(self.now)
        self.memory.step(self.now)
        self.assertEqual(len(self.jobs()), 1)
        self.assertEqual(self.tasks()[0]["status"], "PENDING")
        self.assertIn("Источник:", self.jobs()[0][1]["text"])

    def test_revoke_removes_tasks_and_queued_content(self):
        self.send("Купи молоко")
        self.command("/tasks")
        self.send("/archive_revoke")
        self.assertEqual(self.tasks(), [])
        self.assertNotIn("Купи молоко", repr(self.jobs()))

    def test_deleted_source_expiry_and_memory_stays_permanent(self):
        mid = self.send("Купи молоко")
        self.send("", kind="deleted_business_messages", message_ids=[mid])
        self.assertEqual(self.tasks(), [])
        self.send("Купи хлеб")
        self.send("Купи воду")
        # Per-dialog toggles were removed: Memory keeps running without any command.
        self.assertEqual(len(self.tasks()), 2)
        self.now += 31 * 86400
        self.memory.step(self.now)
        self.assertEqual(self.tasks(), [])
        self.assertNotIn("Купи воду", repr(self.jobs()))

    def test_private_payload_encrypted_and_owner_isolated(self):
        self.send("Купи СИНТЕТИЧЕСКИЙ_СЕКРЕТ")
        task = self.tasks()[0]
        self.assertEqual(self.memory.rows(999), [])
        self.assertIsNone(self.memory.get_task(999, task["id"]))
        self.store.db.commit()
        self.assertNotIn(b"\xd0\xa1\xd0\x98\xd0\x9d\xd0\xa2", self.path.read_bytes())
        before = self.tasks()
        self.command("/task_cancel " + task["id"], owner=999)
        self.assertEqual(self.tasks(), before)

    def test_callback_owner_revision_and_queued_ack(self):
        self.send("Купи молоко")
        task = self.tasks()[0]
        self.clear()
        q = {
            "id": "test-query",
            "from": {"id": 11},
            "message": {
                "chat": {"id": 11, "type": "private"},
                "from": {"id": 99, "is_bot": True},
            },
            "data": f"jm:done:{task['id']}:1",
        }
        self.assertEqual(Accounts.callback_sender(q, 99), 11)
        self.assertIsNone(Accounts.callback_sender(q, 100))
        with self.store.db:
            bot.handle(
                self.store, {"callback_query": {**q, "from": {"id": 33}}}, None, None
            )
        self.assertEqual(self.tasks()[0]["status"], "PENDING")
        with self.store.db:
            bot.handle(self.store, {"callback_query": q}, None, None)
        self.assertEqual(self.tasks()[0]["status"], "COMPLETED")
        sent = []
        self.store.deliver(lambda m, **p: sent.append((m, p)))
        self.assertEqual(sent[0][0], "answerCallbackQuery")
        self.assertNotIn("_journal_owner", sent[0][1])

    def test_unsupported_protected_content_not_used_by_memory(self):
        self.send("Купи молоко", has_protected_content=True)
        self.send("Купи хлеб", ttl_seconds=10)
        self.assertEqual(self.tasks(), [])

    def test_timezone_changes_only_future_tasks(self):
        self.send("Купи молоко завтра в 18:00")
        due = self.tasks()[0]["due"]
        self.command("/timezone Asia/Yekaterinburg")
        self.send("Проверь сервер завтра в 18:00")
        self.assertEqual(self.tasks()[0]["due"], due)
        self.assertEqual(due - self.tasks()[1]["due"], 7200)

    def test_limits_ambiguous_deadline_and_source_not_found(self):
        self.send("Купи молоко завтра в 18:00 или 19:00")
        self.assertEqual(self.tasks(), [])
        self.command("/task_due invalid завтра")
        self.assertIn("недоступна", self.jobs()[-1][1]["text"])
        self.command("/timezone Invalid/Zone")
        self.assertEqual(self.memory.zone(11), "Europe/Moscow")

    def test_stale_callback_and_cross_dialog_reply_cannot_mutate(self):
        self.send("Купи молоко")
        task = self.tasks()[0]
        q = {
            "id": "query",
            "from": {"id": 11},
            "message": {
                "chat": {"id": 11, "type": "private"},
                "from": {"id": 99, "is_bot": True},
            },
            "data": f"jm:cancel:{task['id']}:0",
        }
        self.memory.callback(11, q)
        self.assertEqual(self.tasks()[0]["status"], "PENDING")
        self.send(
            "Завтра",
            reply_to_message={
                "message_id": task["mid"],
                "chat": {"id": 33},
                "business_connection_id": "abc",
            },
        )
        self.assertIsNone(self.tasks()[0]["due"])

    def test_old_code_projection_consumption_reconciles_on_return(self):
        self.send("Купи молоко завтра в 18:00")
        self.clear()
        with self.store.db:
            self.store.forget("memory_pending", 11)
        self.account.close()
        self.open()
        self.assertEqual(self.memory.pending(11), [])
        self.assertEqual(self.tasks()[0]["status"], "CANCELLED")

    def test_registry_dispatch_and_argument_hints_for_all_commands(self):
        for command in COMMANDS:
            if command.name == "runtime_status":
                continue  # Runtime interception tested separately.
            self.clear()
            self.command("/" + command.name)
            self.assertTrue(self.jobs(), command.name)
            if command.syntax and not command.syntax.startswith("["):
                self.assertIn("Формат:", self.jobs()[0][1]["text"], command.name)

    def test_disable_trigger_purges_new_tasks_and_queue(self):
        from journal_memory import LegacyMemory

        self.send("Купи молоко")
        self.command("/tasks")
        with self.store.db:
            LegacyMemory(self.store, self.store.archive, bot.format_time).disable(
                11, 22
            )
        self.assertEqual(self.tasks(), [])
        self.assertNotIn("Купи молоко", repr(self.jobs()))
        self.assertEqual(
            self.store.db.execute("SELECT count(*) FROM jm_sources").fetchone()[0], 0
        )

    def test_legacy_dict_context_settings_and_task_delete_tombstone(self):
        with self.store.db:
            self.store.put({"messages": 123, "hours": 12}, "memory_context", 11, 22)
        self.assertEqual(self.memory.context_settings(11, 22), (123, 12))
        mid = self.send("Купи молоко")
        task = self.tasks()[0]
        self.command("/task_delete " + task["id"])
        self.send("Купи молоко", mid=mid)
        self.assertEqual(self.tasks(), [])


class MenuTest(unittest.IsolatedAsyncioTestCase):
    def test_registry_and_actual_dispatch_no_internal_commands(self):
        names = {c.name for c in COMMANDS}
        self.assertEqual(len(names), len(COMMANDS))
        self.assertLessEqual(len(menu()), 100)
        for c in COMMANDS:
            self.assertRegex(c.name, r"^[a-z][a-z0-9_]{0,31}$")
            self.assertLessEqual(len(c.description), 256)
            self.assertIn("/" + c.name, help_text())
            self.assertIn(
                c.handler, ("owner", "archive", "memory", "search", "runtime", "voice", "ui")
            )
        self.assertFalse(
            names
            & {
                "debug_on",
                "probe_on",
                "archive_offer",
                "timer",
                "pair",
            }
        )

    async def test_menu_idempotent_and_language_scopes(self):
        class API:
            def __init__(self):
                self.values = {}
                self.calls = []
                self.button = {}

            async def call(self, method, **params):
                self.calls.append(method)
                key = (
                    json.dumps(params.get("scope"), sort_keys=True),
                    params.get("language_code"),
                )
                if method == "getMyCommands":
                    return self.values.get(key, [])
                if method == "setMyCommands":
                    self.values[key] = params["commands"]
                    return True
                if method == "getChatMenuButton":
                    return self.button
                if method == "setChatMenuButton":
                    self.button = params["menu_button"]
                    return True

        api = API()
        reg = CommandMenu(api, bot.ApiError)
        self.assertTrue(await reg.reconcile())
        self.assertEqual(api.calls.count("setMyCommands"), 6)
        self.assertTrue(await reg.reconcile())
        self.assertEqual(api.calls.count("setMyCommands"), 6)
        self.assertEqual(api.calls.count("setChatMenuButton"), 1)
        self.assertTrue(await reg.reconcile(11))
        self.assertEqual(api.calls.count("setMyCommands"), 9)

    async def test_errors_retry_nonfatal_and_cancellation(self):
        class API:
            async def call(self, method, **params):
                raise bot.ApiError(403)

        reg = CommandMenu(API(), bot.ApiError)
        self.assertFalse(await reg.reconcile())
        reg.ensure(11)
        reg.ensure(11)
        self.assertEqual(len(reg.running), 1)
        await reg.close()


class ModelTest(unittest.TestCase):
    def test_safe_json_inference_matches_exported_classifier(self):
        # Golden predictions cover roles and held-out constructions, without sklearn at runtime.
        from journal_classifier import model, IntentModel

        classifier = model()
        self.assertIsNotNone(classifier)
        for text, role, label in [
            ("купи молоко", "peer", "instruction"),
            ("я отправлю отчёт", "owner", "commitment"),
            ("он должен отправить документ", "peer", "third_party"),
        ]:
            self.assertEqual(classifier.predict(normalize(text), role)[0], label)
        with self.assertRaises(ValueError):
            IntentModel({"format": 99})
        self.assertEqual(
            classify(
                "По поводу обсуждения: напомни мне оплатить интернет", "owner"
            ).decision,
            "create",
        )
        self.assertNotEqual(classify("Я люблю мороженое", "owner").decision, "create")
        self.assertNotEqual(classify("Я читаю книгу", "owner").decision, "create")

    def test_dataset_groups_and_duplicates_are_separated(self):
        rows = [
            json.loads(l)
            for l in (Path(__file__).resolve().parents[1] / "nlp/dataset-v1.jsonl")
            .read_text()
            .splitlines()
        ]
        self.assertGreaterEqual(len(rows), 2000)
        self.assertLessEqual(len(rows), 5000)
        groups = {}
        texts = {}
        for r in rows:
            self.assertEqual(groups.setdefault(r["group"], r["split"]), r["split"])
            self.assertEqual(
                texts.setdefault((r["role"], r["text"]), r["split"]), r["split"]
            )
        self.assertEqual(set(groups.values()), {"train", "validation", "test"})


class ConcurrentMemoryTest(unittest.IsolatedAsyncioTestCase):
    async def test_heavy_nlp_does_not_block_other_profile_or_callbacks(self):
        from journal_runtime import Runtime
        from qa.test_concurrency import FakeAPI, direct, event

        with tempfile.TemporaryDirectory() as folder:
            api = FakeAPI()
            keys = {}
            with patch.object(
                bot,
                "key_for",
                side_effect=lambda key, path: keys.setdefault(
                    key, Fernet.generate_key()
                ),
            ):
                runtime = Runtime(
                    bot,
                    Path(folder) / "journal-99.sqlite3",
                    Fernet.generate_key(),
                    99,
                    api,
                )
                task = asyncio.create_task(runtime.run())

                async def until(predicate):
                    end = time.monotonic() + 10
                    while not predicate():
                        if time.monotonic() > end:
                            raise AssertionError("Runtime timeout")
                        await asyncio.sleep(0.01)

                try:
                    self.assertTrue(
                        runtime.ingest(
                            [direct(1, 11, "/version"), direct(2, 12, "/version")]
                        )
                    )
                    await until(lambda: len(api.sent) >= 2)
                    api.sent.clear()
                    updates = [
                        event(
                            100 + i,
                            11,
                            i,
                            text=f"Пожалуйста, перепроверь синтетический расчёт {i} завтра в 18:00",
                        )
                        for i in range(1, 21)
                    ]
                    updates.append(direct(200, 12, "/version"))
                    start = time.monotonic()
                    self.assertTrue(runtime.ingest(updates))
                    await until(
                        lambda: any(p.get("chat_id") == 12 for _, _, p in api.sent)
                    )
                    self.assertLess(time.monotonic() - start, 2)
                    await until(
                        lambda: (
                            runtime.db.execute(
                                "SELECT count(*) FROM jr_inbox"
                            ).fetchone()[0]
                            == 0
                        )
                    )
                    async with runtime.owner_locks[11]:
                        tasks = await runtime.work(
                            11, lambda a: a.store.memory.rows(11)
                        )
                    async with runtime.owner_locks[12]:
                        other = await runtime.work(
                            12, lambda a: a.store.memory.rows(12)
                        )
                    self.assertEqual(len(tasks), 20)
                    self.assertEqual(other, [])
                    query = {
                        "id": "runtime-query",
                        "from": {"id": 11},
                        "message": {
                            "chat": {"id": 11, "type": "private"},
                            "from": {"id": 99, "is_bot": True},
                        },
                        "data": f"jm:done:{tasks[0]['id']}:1",
                    }
                    self.assertTrue(
                        runtime.ingest([{"update_id": 201, "callback_query": query}])
                    )
                    await until(
                        lambda: any(m == "answerCallbackQuery" for _, m, _ in api.sent)
                    )
                    self.assertFalse(any("_journal_owner" in p for _, _, p in api.sent))
                finally:
                    runtime.stopping.set()
                    await task


class MenuFailureTest(unittest.IsolatedAsyncioTestCase):
    async def test_set_commands_and_menu_button_errors_are_nonfatal(self):
        from unittest.mock import AsyncMock

        for failure in ("setMyCommands", "setChatMenuButton"):
            calls = []

            class API:
                async def call(self, method, **params):
                    calls.append(method)
                    if method == failure:
                        raise bot.ApiError(503, retry=1)
                    if method == "getMyCommands":
                        return [] if failure == "setMyCommands" else menu()
                    if method == "getChatMenuButton":
                        return {"type": "default"}
                    return True

            registry = CommandMenu(API(), bot.ApiError)
            with patch("journal_commands.asyncio.sleep", new_callable=AsyncMock):
                self.assertFalse(await registry.reconcile())
            self.assertEqual(calls.count(failure), 3)
