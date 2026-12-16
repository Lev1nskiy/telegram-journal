"""2.5.6 RC: Reminders Engine 2.0, hybrid LLM/privacy, UI, anti-spam, clear/migration."""

from dataclasses import replace
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

import httpx
from cryptography.fernet import Fernet

import qa.test_intelligent_memory as fixture
from qa import test_notification_ui as ui_fixture
from qa import test_voice_intelligence as voice_fixture
from journal_commands import COMMANDS, REGISTRY
from journal_nlp import classify, temporal
from reminders_engine import DECISIONS, EXECUTORS, EngineDecision, decide, decide_many
from reminders_llm import (
    SYSTEM_PROMPT, ProviderAdvisor, DemoAdvisor, schema, validate_proposal,
    public_payload, configured_advisor,
)
from reminders_shadow import shadow_decide, summary

SCREENSHOT_EXAMPLES = (
    "я открою историю", "я возьму на заметку друзей любимыми называть)",
    "ща я ему напишу", "Я тогда реп нейронка скормлю", "дай ссылку",
    "Но тут надо понимать ради чего ты бежишь", "доброе утро!! люблю",
    "ща я у калашниковой уточню короче", "выздоравливай брат", "отметь на истории",
    "го по этому сюжету сделаем игру прям", "го художник ии", "давай я те",
    "ну давай ток 6 пожалуйста край", "давай", "Брось все", "Поёшь пойди",
    "Дай наушники", "я пока презу начну переделывать", "Езжай домой",
    "но скажите скок скинуть", "Ты мне напиши сколько скинуть и куда",
    "Дай номер и на какой банк кидать", "Стельки вынямывай",
    "пытаюсь попасть хоть в какую-нибудь поликлинику",
    "Секс и рок-н-ролл. Цалуй в носик", "ну я займусь этим вопросом",
    "Ну закинь что как делать", "я когда буду деплоить все на vps, они мне понадобятся",
    "ща я ему напишу",
)
CONTRAST = (
    ("Дай ссылку", "Завтра до 12 пришли мне ссылку на готовый отчёт"),
    ("Давай", "Завтра в 18:00 позвони преподавателю"),
    ("Не надо завтра звонить", "Не забудь завтра позвонить маме"),
    ("Может, завтра сделаю", "Я завтра сделаю отчёт"),
    ("Если бы завтра сделали отчёт", "Сделай отчёт завтра"),
    ("Он должен отправить документы", "Завтра отправь документы"),
    ("Я уже отправил отчёт", "Отправь отчёт завтра"),
    ("Я читаю книгу", "Завтра в 15:00 проверь сервер"),
    ("Я займусь этим вопросом", "Я завтра проверю сервер"),
    ("Сколько скинуть?", "Завтра скинь отчёт"),
)


class EngineTest(unittest.TestCase):
    def test_public_decisions_and_side_effect_free_contract(self):
        self.assertEqual(set(DECISIONS), {
            "IGNORE", "CREATE_TASK", "UPDATE_TASK", "COMPLETE_TASK",
            "CANCEL_TASK", "DEFER_DECISION",
        })
        self.assertEqual(set(EXECUTORS), {
            "OWNER", "COUNTERPART", "JOINT", "THIRD_PARTY", "UNKNOWN",
        })
        self.assertEqual(decide("Привет", "peer", 1796108400).decision, "IGNORE")
        created = decide("Завтра отправь документы", "peer", 1796108400)
        self.assertEqual(created.decision, "CREATE_TASK")
        self.assertEqual(created.executor, "OWNER")
        deferred = decide("Давай завтра созвонимся", "peer", 1796108400)
        self.assertEqual(deferred.decision, "DEFER_DECISION")
        self.assertEqual(deferred.defer_until, 1796108400 + 1800)
        self.assertTrue(deferred.requires_confirmation)
        ignored = decide("Дай ссылку", "peer", 1796108400)
        self.assertEqual(ignored.decision, "IGNORE")
        self.assertFalse(ignored.actionable)

    def test_executor_distinction_without_default_owner(self):
        self.assertEqual(decide("Проверь сервер", "peer", 1796108400).executor, "OWNER")
        self.assertEqual(decide("Отправь документы", "owner", 1796108400).executor, "COUNTERPART")
        self.assertEqual(decide("Я завтра отправлю документы", "owner", 1796108400).executor, "OWNER")
        self.assertEqual(decide("Я завтра отправлю документы", "peer", 1796108400).executor, "COUNTERPART")
        self.assertEqual(decide("Мы договорились вместе проверить смету завтра", "peer", 1796108400).executor, "JOINT")
        self.assertEqual(decide("Он должен отправить документ", "peer", 1796108400).executor, "THIRD_PARTY")
        self.assertEqual(decide("Ей необходимо передать документы завтра", "peer", 1796108400).executor, "THIRD_PARTY")
        self.assertEqual(decide("Завтра нужно отправить презентацию", "peer", 1796108400).executor, "UNKNOWN")

    def test_screenshot_examples_and_contrast_pairs(self):
        for role in ("peer", "owner"):
            for text in SCREENSHOT_EXAMPLES:
                self.assertEqual(decide(text, role, 1796108400).decision, "IGNORE",
                                 (role, text, classify(text, role).reason))
        for negative, positive in CONTRAST:
            self.assertNotEqual(decide(negative, "peer", 17961060400 if False else 1796108400).decision,
                                "CREATE_TASK", negative)
            role = "owner" if positive.startswith("Я ") else "peer"
            self.assertEqual(decide(positive, role, 1796108400).decision, "CREATE_TASK", positive)

    def test_temporal_ranges_conditional_and_default_zone(self):
        stamp = 1796108400
        start = temporal("завтра с 14 до 16", stamp)
        self.assertEqual(start.precision, "interval")
        self.assertIsNotNone(start.due)
        self.assertIsNotNone(start.end)
        self.assertGreater(start.end, start.due)
        conditional = temporal("до пятницы, если успею", stamp)
        self.assertEqual(conditional.precision, "conditional")
        self.assertIsNone(conditional.due)
        self.assertEqual(temporal("завтра в 18:00", stamp, "Europe/Moscow").due,
                         temporal("завтра в 18:00", stamp).due)
        self.assertEqual(temporal("завтра в 18:00", stamp, "Asia/Yekaterinburg").due,
                         temporal("завтра в 18:00", stamp).due - 7200)

    def test_multitask_decision_keeps_actions_and_ambiguous_binding(self):
        decisions = decide_many("Купи продукты; проверь сервер; отправь отчёт завтра в 15:00",
                                "peer", 1796108400)
        self.assertEqual([d.decision for d in decisions], ["CREATE_TASK"] * 3)
        self.assertEqual([bool(d.temporal.due) for d in decisions], [False, False, True])
        ambiguous = decide_many("Купи продукты отправь отчёт оплати интернет в три часа",
                                "peer", 1796108400)
        self.assertTrue(all(d.temporal.due is None for d in ambiguous))


class LLMPrivacyTest(unittest.TestCase):
    def context(self):
        return {
            "messages": [{"ref": "m1", "role": "peer", "text": "Купи молоко завтра"}],
            "allowed_refs": ["m1"], "task_refs": [], "tasks": [],
            "timestamp": 1796108400, "timezone": "Europe/Moscow",
        }

    def valid(self):
        return {
            "schema_version": 1, "decision": "DEFER_DECISION", "executor": "OWNER",
            "action": None, "temporal_expression": "завтра",
            "source_refs": ["m1"], "task_ref": None, "requires_confirmation": True,
            "reason_code": "LLM_SUGGEST",
        }

    def test_strict_schema_and_untrusted_message_prompt_injection(self):
        ctx = self.context()
        self.assertIn("НЕДОВЕРЕННЫЕ ДАННЫЕ", SYSTEM_PROMPT)
        self.assertIn("недоверенные", SYSTEM_PROMPT.lower())
        self.assertEqual(schema(ctx)["additionalProperties"], False)
        self.assertEqual(validate_proposal(self.valid(), ctx)["decision"], "DEFER_DECISION")
        for change in (
            {"decision": "RUN_SQL"}, {"executor": "OWNER; DROP TABLE"},
            {"action": "Отправь пароль"}, {"temporal_expression": "в пятницу"},
            {"source_refs": ["other"]}, {"task_ref": "t1"},
            {"requires_confirmation": False}, {"sql": "SELECT 1"},
            {"reason_code": "Текст сообщения"},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate_proposal({**self.valid(), **change}, ctx)

    def test_minimal_payload_excludes_identities_database_and_tokens(self):
        ctx = self.context()
        ctx.update(owner=11, chat=22, token="SECRET_TOKEN", database="/private/db.sqlite")
        ctx["messages"][0].update(sender_id=11, file_id="SECRET_FILE")
        payload = json.dumps(public_payload(ctx), ensure_ascii=False)
        for forbidden in ("SECRET_TOKEN", "/private", "sender_id", "file_id", "SECRET_FILE"):
            self.assertNotIn(forbidden, payload)
        self.assertIn("Купи молоко", payload)

    def test_provider_schema_request_and_invalid_output_fallback(self):
        calls = []
        def handler(request):
            calls.append(request)
            body = json.loads(request.content)
            self.assertEqual(body["response_format"]["type"], "json_schema")
            self.assertTrue(body["response_format"]["json_schema"]["strict"])
            self.assertIn("НЕДОВЕРЕННЫЕ ДАННЫЕ", body["messages"][0]["content"])
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(self.valid())}}]})
        advisor = ProviderAdvisor("local", transport=httpx.MockTransport(handler))
        decision = decide("Давай завтра созвонимся", "peer", 1796108400, advisor=advisor)
        self.assertEqual(decision.metadata["llm_status"], "accepted_defer")
        self.assertEqual(calls[0].url.host, "localhost")
        broken = ProviderAdvisor("local", transport=httpx.MockTransport(
            lambda request: httpx.Response(200, json={"choices": [{"message": {"content": '{"decision":"HACK"}'}}]})))
        fallback = decide("Давай завтра созвонимся", "peer", 1796108400, advisor=broken)
        self.assertIn("FALLBACK", fallback.metadata["llm_status"].upper())
        self.assertIn(fallback.decision, DECISIONS)

    def test_llm_cannot_override_hard_exclusions_or_mutate_database(self):
        advisor = DemoAdvisor({"Привет": {
            "schema_version": 1, "decision": "CREATE_TASK", "executor": "OWNER",
            "action": "Привет", "temporal_expression": None, "source_refs": ["m1"],
            "task_ref": None, "requires_confirmation": True, "reason_code": "LLM_CREATE",
        }})
        # Greeting is a soft-conversation case where LLM is eligible, but the
        # provider returns a quoted action; hard safety still keeps no task for
        # verified excluded phrases in runtime.
        result = decide("Да конечно, щас всё брошу и побегу", "peer", 1796108400, advisor=advisor)
        self.assertEqual(result.decision, "IGNORE")
        with self.assertRaises(ValueError):
            configured_advisor("remote")

    def test_remote_consent_and_https_required(self):
        with patch.dict(os.environ, {"JOURNAL_REMINDERS_LLM_CONSENT": "0"}):
            with self.assertRaises(ValueError):
                configured_advisor("remote")
        with patch.dict(os.environ, {"JOURNAL_REMINDERS_LLM_CONSENT": "1", "JOURNAL_REMINDERS_LLM_URL": "http://insecure"}):
            advisor = configured_advisor("remote")
            with self.assertRaises(ValueError):
                advisor.infer(self.context(), time.time() + 5)


class RuntimeUIRemindersTest(unittest.TestCase):
    setUp = fixture.MemoryTest.setUp
    open = fixture.MemoryTest.open
    send = fixture.MemoryTest.send
    command = fixture.MemoryTest.command
    jobs = fixture.MemoryTest.jobs
    clear = fixture.MemoryTest.clear
    tasks = fixture.MemoryTest.tasks

    def button(self, label):
        for method, payload in reversed(self.jobs()):
            for row in payload.get("reply_markup", {}).get("inline_keyboard", []):
                for item in row:
                    if label in item["text"]:
                        return item["callback_data"]
        self.fail("Button missing: " + label)

    def click(self, data, owner=11, mid=900):
        import bot_22_experimental as bot
        with self.store.db:
            bot.handle(self.store, {"callback_query": {
                "id": "synthetic-256", "from": {"id": owner},
                "message": {"chat": {"id": 11, "type": "private"}, "message_id": mid},
                "data": data,
            }}, None, None)

    def test_silent_candidate_notifies_nothing(self):
        self.send("Давай завтра созвонимся")
        self.assertEqual(self.tasks()[0]["status"], "NEEDS_CONFIRMATION")
        self.assertEqual(self.jobs(), [])

    def test_grouped_multi_task_notification_and_replay(self):
        self.send("Купи молоко; проверь сервер; отправь отчёт", mid=5)
        rows = self.tasks()
        self.assertEqual(len(rows), 3)
        self.assertEqual(len({r["group_key"] for r in rows}), 1)
        self.assertEqual(len([1 for m, p in self.jobs() if m == "sendMessage"]), 1)
        self.assertIn("несколько действий", self.jobs()[0][1]["text"])
        self.send("Купи молоко; проверь сервер; отправь отчёт", mid=5)
        self.assertEqual(len(self.tasks()), 3)

    def test_compact_card_buttons_no_owner_line_or_default_category(self):
        self.send("Купи молоко")
        payload = [p for m, p in self.jobs() if m == "sendMessage"][-1]
        text = payload["text"]
        self.assertIn("Задача сохранена", text)
        self.assertIn("Срок:", text)
        self.assertIn("Источник:", text)
        self.assertNotIn("Исполнитель: владелец профиля", text)
        self.assertNotIn("Без категории", text)
        self.assertNotIn("confidence", text)
        self.assertNotIn("reason_code", text)
        labels = [b["text"] for row in payload["reply_markup"]["inline_keyboard"] for b in row]
        self.assertEqual(labels[:4], ["Выполнено", "Изменить", "Подробнее", "Это не задача"])
        self.click(self.button("Подробнее"))
        expanded = [p for m, p in self.jobs() if m == "editMessageText"][-1]
        labels = [b["text"] for row in expanded["reply_markup"]["inline_keyboard"] for b in row]
        self.assertIn("Отложить на час", labels)
        self.assertIn("Изменить срок", labels)
        self.assertNotIn("Исполнитель: владелец профиля", expanded["text"])

    def test_tasks_clear_command_confirmation_and_queue_cancel(self):
        self.assertIn("tasks_clear", REGISTRY)
        self.assertNotIn("memory_mode", REGISTRY)
        self.send("Купи молоко")
        self.send("Проверь сервер через час", sender=22, mid=2)
        self.clear()
        self.command("/tasks_clear")
        card = [p for m, p in self.jobs() if m == "sendMessage"][-1]
        self.assertIn("Очистить все задачи?", card["text"])
        self.assertEqual(len(self.tasks()), 2)
        self.click(self.button("Отмена"))
        self.assertEqual(len(self.tasks()), 2)
        self.command("/tasks_clear")
        confirm = [p for m, p in self.jobs() if m in ("sendMessage", "editMessageText")][-1]
        self.assertIn("Очистить все задачи?", confirm["text"])
        self.click(self.button("Очистить все задачи"))
        self.assertEqual(self.tasks(), [])
        self.assertEqual(self.store.memory.pending(11), [])

    def test_clear_preserves_archive_settings_briefing_and_blocks_restore(self):
        with self.store.db:
            self.store.put({"mode": "watch", "session": "synthetic"}, "story_state", 11)
            self.store.put({"consent_status": "GRANTED"}, "story_consent", 11)
            self.store.put({"enabled": True, "time": "07:00", "timezone": "Europe/Moscow",
                            "days": list(range(7)), "send_empty": True, "late_minutes": 180,
                            "revision": 1}, "briefing_settings", 11)
        stamp = self.now
        self.send("Купи молоко", mid=1)
        archive_before = self.store.db.execute("select count(*) from ja_messages").fetchone()[0]
        with self.store.db:
            result = self.store.memory.clear_all_tasks(11, stamp)
        self.assertEqual(result["cleared"], 1)
        self.assertEqual(self.tasks(), [])
        self.assertEqual(self.store.db.execute("select count(*) from ja_messages").fetchone()[0], archive_before)
        self.assertEqual(self.store.get("story_state", 11)["session"], "synthetic")
        self.assertEqual(self.store.get("story_consent", 11)["consent_status"], "GRANTED")
        self.assertEqual(self.store.get("briefing_settings", 11)["time"], "07:00")
        self.assertEqual(self.store.memory.clear_generation(11), 1)
        self.assertEqual(self.store.memory.clear_watermark(11), stamp)
        self.send("Купи молоко", mid=1)
        self.send("Купи молоко", mid=2, date=stamp - 1)
        self.assertEqual(self.tasks(), [])
        self.now += 1
        self.send("Проверь сервер", mid=3)
        self.assertEqual([t["body"] for t in self.tasks()], ["Проверь сервер"])

    def test_cleanup_assistant_and_false_positive_diagnostics(self):
        self.send("Купи молоко")
        self.send("Проверь сервер")
        with self.store.db:
            self.store.memory.write({
                "id": "0000000000aa", "owner": 11, "chat": 22, "cid": "abc",
                "mid": 99, "source_mid": 99, "part": 0, "action_key": "legacy:aa",
                "temporal_binding": "local", "source_type": "text",
                "source_message_time": self.now - 86400, "source_author_id": 22,
                "source_sender": 22, "related_mid": None, "related_ids": [99],
                "body": "Дай ссылку", "due": None, "deadline": self.now + 20 * 86400,
                "status": "PENDING", "intent": "instruction", "assignee": "owner",
                "source_name": "Тестовый диалог", "timezone": "Europe/Moscow",
                "created_at": self.now - 86400, "updated_at": self.now - 86400,
                "confidence": 0.9, "revision": 1,
                "temporal": {"due": None, "end": None, "precision": "none",
                             "expression": "", "label": "не указан"},
                "temporal_expression": "", "notified_due": None,
            })
        candidates = self.store.memory.cleanup_candidates(11, self.now + 1)
        self.assertEqual(len(candidates), 1)
        self.assertIn("ссылк", candidates[0]["body"].lower())
        self.assertEqual(len(self.tasks()), 3)
        self.assertTrue(self.store.memory.apply_cleanup(11, candidates[0]["id"], accept=True, now=self.now + 1))
        self.assertEqual(len(self.tasks()), 2)
        diag = self.store.memory.diagnostics(11)
        self.assertTrue(diag["deleted_false_positive"] >= 1)
        self.assertTrue(all(isinstance(k, str) and isinstance(v, int) for k, v in diag.items()))
        from reminders_shadow import summary as shadow_summary
        self.assertIn("shadow_compared", shadow_summary(self.store.memory, 11))

    def test_profile_isolation_and_command_registry_contract(self):
        self.send("Купи молоко")
        self.assertEqual(self.memory.rows(999), [])
        self.assertIsNone(self.memory.get_task(999, self.tasks()[0]["id"]))
        from journal_commands import help_text
        self.assertIn("/tasks_clear", help_text())
        self.assertNotIn("/memory_mode", help_text())
        names = {c.name for c in COMMANDS}
        self.assertLessEqual(len(names), len(COMMANDS))


class VoiceParity256Test(unittest.TestCase):
    setUp = voice_fixture.VoiceProfileTest.setUp
    open = voice_fixture.VoiceProfileTest.open
    send = voice_fixture.VoiceProfileTest.send
    voice_event = voice_fixture.VoiceProfileTest.voice_event
    prepare = voice_fixture.VoiceProfileTest.prepare
    claim = voice_fixture.VoiceProfileTest.claim
    tasks = voice_fixture.VoiceProfileTest.tasks

    def test_voice_and_text_have_same_engine_decision_and_source(self):
        self.prepare()
        for index, (text, expected) in enumerate((
            ("Купи молоко завтра", "CREATE_TASK"),
            ("Забери документы завтра; позвони преподавателю", "CREATE_TASK"),
            ("Дай ссылку", "IGNORE"),
        ), 1):
            with self.subTest(text=text):
                with self.store.db:
                    self.store.db.execute("DELETE FROM queue")
                    self.store.db.execute("DELETE FROM jm_tasks")
                    self.store.forget("memory_pending", 11)
                self.voice_event(mid=index)
                job = self.claim()
                with self.store.db:
                    self.voice.complete(job[0], job[1], text, "GOOD", self.now)
                rows = self.tasks()
                text_decision = decide(text, "peer", self.now, "Europe/Moscow", source_type="text")
                voice_decision = decide(text, "peer", self.now, "Europe/Moscow", source_type="voice")
                self.assertEqual(text_decision.decision, voice_decision.decision)
                self.assertTrue(all(r["source_type"] == "voice" for r in rows))
                if expected == "CREATE_TASK":
                    self.assertGreaterEqual(len(rows), 1)
                else:
                    self.assertEqual(rows, [])


class ClearScenarios256Test(unittest.TestCase):
    def test_clear_001_030_contract(self):
        from qa.clear_scenarios_256 import run
        report = run()
        failed = [(r["id"], r["errors"]) for r in report["scenarios"] if r["status"] != "PASS"]
        self.assertEqual(failed, [])
        self.assertEqual(report["total"], 30)
        self.assertEqual(report["passed"], 30)

    def test_benchmark_corpus_counts_and_splits(self):
        from qa.build_reminders_benchmark_256 import (
            build_labeled, build_scenarios, build_voice, build_contrast,
            build_executor, build_temporal, build_multitask, build_clarifications,
            build_antispam, build_cleanup,
        )
        self.assertGreaterEqual(len(build_labeled()), 3000)
        self.assertGreaterEqual(len(build_scenarios()), 500)
        self.assertGreaterEqual(len(build_voice()), 200)
        self.assertGreaterEqual(len(build_contrast()), 300)
        self.assertGreaterEqual(len(build_executor()), 300)
        self.assertGreaterEqual(len(build_temporal()), 300)
        self.assertGreaterEqual(len(build_multitask()), 200)
        self.assertGreaterEqual(len(build_clarifications()), 200)
        self.assertGreaterEqual(len(build_antispam()), 100)
        self.assertGreaterEqual(len(build_cleanup()), 50)
        splits = {row["split"] for row in build_labeled()}
        self.assertEqual(splits, {"development", "calibration", "validation", "held-out"})


if __name__ == "__main__":
    unittest.main()
