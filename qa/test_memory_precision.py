"""Synthetic semantic analogues only; no private Live QA messages."""

import unittest
from unittest.mock import patch
import qa.test_intelligent_memory as fixture
from journal_nlp import classify, Decision
from memory_eligibility import eligibility

NEGATIVE = (
    "Нам дождя налило, весь вечер лил",
    "обедать сейчас будем",
    "вот бы нам этак 😅",
    "Ладно, кушайте и отдыхайте",
    "Пытаемся",
    "Код доступа приходится каждый раз вводить",
    "Мы уже едем",
    "Сейчас работаем",
    "Мы такое любим",
    "Живем понемногу",
    "Мы всегда так делаем",
    "Систему надо перезагружать каждый раз",
    "Какой приятный вечер",
    "Если бы мы купили билеты",
    "Представь себе",
    "Спокойной ночи, отдыхайте",
)


class PrecisionTest(unittest.TestCase):
    setUp = fixture.MemoryTest.setUp
    open = fixture.MemoryTest.open
    send = fixture.MemoryTest.send
    command = fixture.MemoryTest.command
    jobs = fixture.MemoryTest.jobs
    clear = fixture.MemoryTest.clear
    tasks = fixture.MemoryTest.tasks

    def test_negative_analogues_full_pipeline_all_modes(self):
        for mode in ("strict", "balanced", "extended"):
            self.command("/memory_mode " + mode)
            self.clear()
            for text in NEGATIVE:
                for sender in (11, 22):
                    self.send(text, sender=sender)
            self.assertEqual(self.tasks(), [], mode)
            self.assertEqual(self.jobs(), [], mode)

    def test_joint_plans_require_action_and_agreement(self):
        for text in (
            "Давай завтра созвонимся",
            "Встретимся в пятницу в 18:00",
            "Давай закажем билеты на субботу",
            "Нам нужно подготовить презентацию до среды",
        ):
            self.assertIn(classify(text, "peer").decision, ("create", "suggest"), text)
        for text in NEGATIVE:
            self.assertEqual(classify(text, "peer").decision, "ignore", text)

    def test_gate_cannot_be_bypassed_by_learned_candidate(self):
        with patch("journal_classifier.model") as m:
            m.return_value.predict.return_value = ("joint_plan", 0.999)
            for text in NEGATIVE:
                self.assertEqual(classify(text, "peer").decision, "ignore", text)
                candidate = Decision("joint_plan", "joint", text, 0.999, "create")
                self.assertEqual(
                    eligibility(text, "peer", candidate).decision, "ignore", text
                )

    def test_precision_keeps_real_polite_tasks_case_independent(self):
        for text in (
            "Не мог бы ты передать документы?",
            "Оплатишь интернет завтра?",
            "Проверь сервер",
            "Не забудь завтра сменить пароль",
        ):
            self.assertEqual(
                classify(text.upper(), "peer", mode="strict").decision, "create", text
            )
        self.send("Не мог бы ты передать документы?")
        self.send("Оплатишь интернет завтра?")
        self.assertEqual(len(self.tasks()), 2)

    def test_strict_candidates_are_silent_listed_on_request(self):
        self.send("Давай завтра созвонимся")
        self.assertEqual(self.tasks()[0]["status"], "NEEDS_CONFIRMATION")
        self.assertEqual(self.jobs(), [])
        self.command("/tasks")
        self.assertGreater(len(self.jobs()), 0)

    def test_mode_change_keeps_existing_tasks_and_callback_owner(self):
        self.send("Купи молоко")
        before = self.tasks()
        for mode in ("balanced", "extended", "strict"):
            self.command("/memory_mode " + mode)
        self.assertEqual(self.tasks(), before)
        self.memory.callback(
            11,
            {
                "id": "synthetic",
                "from": {"id": 22},
                "message": {"chat": {"id": 11}},
                "data": "jmode:extended",
            },
        )
        self.assertEqual(self.memory.mode(11), "strict")

    def test_multi_action_same_source_dedup_and_deletion(self):
        mid = self.send(
            "Забери документы; позвони преподавателю; отправь презентацию завтра"
        )
        self.assertEqual(len(self.tasks()), 3)
        self.send(
            "Забери документы; позвони преподавателю; отправь презентацию завтра",
            mid=mid,
        )
        self.assertEqual(len(self.tasks()), 3)
        with self.store.db:
            self.memory.remove_sources(11, 22, "abc", [mid])
        self.assertEqual(self.tasks(), [])

    def test_multiple_actions_do_not_inherit_deadline(self):
        self.send("Забери документы завтра; позвони преподавателю")
        tasks = self.tasks()
        self.assertEqual(len(tasks), 2)
        self.assertEqual(sum(bool(t["due"]) for t in tasks), 1)

    def test_suggestion_rate_limit_never_suppresses_due_reminders(self):
        self.command("/memory_mode balanced")
        self.clear()
        self.send("Давай завтра созвонимся")
        self.send("Давай закажем билеты на субботу")
        self.assertEqual(len(self.tasks()), 2)
        self.assertEqual(len(self.jobs()), 1)
        self.send("Напомни мне проверить сервер через минуту", sender=11)
        self.clear()
        self.now += 61
        with self.store.db:
            self.memory.step(self.now)
        self.assertEqual(len(self.jobs()), 1)

    def test_uncertain_commitments_and_minimal_pairs(self):
        pairs = (
            ("Фиг знает, подумаю ещё", "Я завтра подготовлю отчет"),
            ("Пока не решил, позвоню ли", "Я завтра позвоню преподавателю"),
            ("Как-нибудь разберусь", "Я проверю сервер завтра"),
            ("Подумаю про документы", "Я передам документы завтра"),
            ("Может потом посмотрю", "Я точно проверю документы в 18:00"),
        )
        for negative, positive in pairs:
            self.assertEqual(classify(negative, "owner").decision, "ignore", negative)
            self.assertEqual(classify(positive, "owner").decision, "create", positive)
            self.send(negative, sender=11)
        self.assertEqual(self.tasks(), [])
        self.assertEqual(self.jobs(), [])
        for text in (
            "ХЗ, ПРИКИНУ ПОТОМ",
            "Посмотрим",
            "Я сделаю потом",
            "Я завтра отправлю",
        ):
            d = classify(text, "owner")
            self.assertEqual(d.decision, "ignore")
            self.assertIn(
                d.reason,
                (
                    "UNCERTAIN_INTENTION",
                    "NON_COMMITTAL_RESPONSE",
                    "VAGUE_FUTURE_ACTION",
                    "MISSING_CONCRETE_ACTION",
                    "UNCONFIRMED_COMMITMENT",
                ),
            )

    def test_uncertainty_does_not_swallow_separate_instruction(self):
        for text in (
            "Пока не решил; отправь документы завтра",
            "Фиг знает, подумаю; проверь сервер",
            "Не уверен, но купи молоко завтра",
        ):
            self.send(text)
        self.assertEqual(len(self.tasks()), 3)
        self.assertEqual(len(self.jobs()), 3)

    def test_conversation_never_confirms_or_moves_existing_task(self):
        self.send("Подготовь отчет завтра в 18:00")
        before = self.tasks()
        self.clear()
        for text in (
            "Завтра холодная погода",
            "Хорошо сегодня отдохнули",
            "С ремонтом теперь лучше завтра",
            "Не надо было вчера документы покупать",
        ):
            self.send(text, sender=11)
        self.assertEqual(self.tasks(), before)
        self.assertEqual(self.jobs(), [])

    def test_rollback_mode_source_deletion_cascades_all_clauses(self):
        mid = self.send(
            "Забери документы; позвони преподавателю; отправь презентацию завтра"
        )
        with self.store.db:
            self.store.db.execute("REPLACE INTO jm_meta VALUES ('rollback245',1)")
            source = self.store.index(("memory_source", 11, "abc", 22, mid))
            first = self.store.db.execute(
                "SELECT task FROM jm_sources WHERE identity=?", (source,)
            ).fetchone()[0]
            self.store.db.execute("DELETE FROM jm_tasks WHERE identity=?", (first,))
        self.assertEqual(self.tasks(), [])
        self.assertEqual(self.jobs(), [])

    def test_correction_changes_deadline_without_duplicate(self):
        self.send("Оплати интернет завтра, нет, послезавтра")
        [task] = self.tasks()
        from journal_nlp import temporal

        self.assertEqual(task["due"], temporal("послезавтра", self.now).due)

    def test_rollback_anchor_exists_when_first_clause_was_ignored(self):
        mid = self.send("Пока не решил; отправь документы завтра; купи молоко")
        self.assertEqual(len(self.tasks()), 2)
        with self.store.db:
            self.store.db.execute("REPLACE INTO jm_meta VALUES ('rollback245',1)")
            key = self.store.index(("memory_source", 11, "abc", 22, mid))
            anchor = self.store.db.execute(
                "SELECT task FROM jm_sources WHERE identity=?", (key,)
            ).fetchone()
            self.assertIsNotNone(anchor)
            self.store.db.execute("DELETE FROM jm_tasks WHERE identity=?", (anchor[0],))
        self.assertEqual(self.tasks(), [])

    def test_courtesy_with_date_still_not_a_practical_task(self):
        for text in (
            "Берегите себя с утра",
            "Улыбайся, все хорошо в понедельник",
            "Отдыхайте вечером",
        ):
            self.send(text)
        self.assertEqual(self.tasks(), [])
        self.assertEqual(self.jobs(), [])
        self.send("Напомни мне отдохнуть завтра", sender=11)
        self.assertEqual(len(self.tasks()), 1)

    def test_dative_third_party_is_never_an_owner_obligation(self):
        for text in (
            "Им нужно обновить приложение в пятницу",
            "Ей необходимо передать документы завтра",
            "Ему надо закончить отчет вечером",
        ):
            for sender in (11, 22):
                self.send(text, sender=sender)
        self.assertEqual(self.tasks(), [])
        self.assertEqual(self.jobs(), [])

    def test_different_subtopic_does_not_cancel_named_task(self):
        self.send("Подготовь документ номер 45")
        before = self.tasks()
        self.clear()
        self.send("Не нужно готовить документы для семинара")
        self.assertEqual(self.tasks(), before)
        self.assertEqual(self.jobs(), [])

    def test_embedded_future_is_not_an_owner_promise(self):
        for text in (
            "Боюсь, что завтра сломаю сервер",
            "Сомневаюсь, что отправлю документы",
            "Не обещаю купить молоко",
        ):
            self.send(text, sender=11)
        self.assertEqual(self.tasks(), [])
        self.assertEqual(self.jobs(), [])

    def test_reported_speech_cannot_escape_through_clause_split(self):
        self.send("Он сказал: забери документы; позвони преподавателю")
        self.assertEqual(self.tasks(), [])
        self.assertEqual(self.jobs(), [])

    def test_sensitivity_modes_have_distinct_admission_without_hard_exclusion_bypass(
        self,
    ):
        self.assertEqual(
            classify("Оплатишь?", "peer", mode="strict").decision, "ignore"
        )
        self.assertEqual(
            classify("Оплатишь?", "peer", mode="balanced").decision, "suggest"
        )
        self.assertEqual(
            classify(
                "Нам нужно подготовить презентацию", "peer", mode="balanced"
            ).decision,
            "ignore",
        )
        self.assertEqual(
            classify(
                "Нам нужно подготовить презентацию", "peer", mode="extended"
            ).decision,
            "suggest",
        )
        for mode in ("strict", "balanced", "extended"):
            self.assertEqual(
                classify("Фиг знает, подумаю потом", "owner", mode=mode).decision,
                "ignore",
            )

    def test_past_and_present_ambiguity_cannot_impersonate_imperative(self):
        for text in (
            "Только что вышли в кабинет",
            "Мы сейчас едем на автобусе с утра",
            "Мы уже пришли на встречу",
            "Вы вчера прислали отчет",
        ):
            self.send(text)
        self.assertEqual(self.tasks(), [])
        self.assertEqual(self.jobs(), [])
        self.send("Пришли документы завтра")
        self.assertEqual(len(self.tasks()), 1)

    def test_spoken_hours_and_composite_relative_numbers(self):
        from journal_nlp import temporal

        for phrase, clock in (
            ("в семнадцать часов", "в 17:00"),
            ("в восемнадцать", "в 18:00"),
            ("к двадцати трем", "к 23:00"),
            ("в семнадцать часов тридцать минут", "в 17:30"),
        ):
            self.assertEqual(
                temporal("завтра " + phrase, self.now).due,
                temporal("завтра " + clock, self.now).due,
                phrase,
            )
        self.assertEqual(
            temporal("через двадцать пять минут", self.now).due, self.now + 1500
        )
        self.assertEqual(
            temporal("через тринадцать минут", self.now).due, self.now + 780
        )
        self.assertEqual(
            temporal("завтра в семнадцать тридцать", self.now).precision, "unknown"
        )
