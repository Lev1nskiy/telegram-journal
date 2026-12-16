"""Final QA regressions for Reminders 2.5.6 RC root-cause fixes."""

import unittest

from journal_nlp import temporal
from reminders_engine import decide
from memory_eligibility import exclusion
from memory_v5 import refine

STAMP = 1804660200  # 2027-03-10 09:30 Europe/Moscow
ZONE = "Europe/Moscow"


class FinalRemindersFixesTest(unittest.TestCase):
    def test_imperative_question_tag_and_ask_question_guard(self):
        for text in ("отправь отчёт завтра, ок?", "завтра до обеда скинь мне документы, ок?",
                     "позвони маме завтра, хорошо?"):
            self.assertEqual(decide(text, "peer", STAMP, ZONE).decision, "CREATE_TASK", text)
        for text in ("Скажи, Ты видел новости?", "Скажи, когда освободишься?"):
            self.assertEqual(decide(text, "peer", STAMP, ZONE).decision, "IGNORE", text)

    def test_temporal_subordinate_and_indirect_request(self):
        for text in ("как освободишься, напиши мне",
                     "когда будешь свободен, отправь документы",
                     "как будет минутка, выясни доступ к серверу",
                     "если сможешь, отправь отчёт"):
            d = decide(text, "peer", STAMP, ZONE)
            self.assertEqual(d.decision, "CREATE_TASK", (text, d.reason_code))
            self.assertEqual(d.executor, "OWNER")
        self.assertEqual(decide("Скажи, когда освободишься?", "peer", STAMP, ZONE).decision, "IGNORE")
        self.assertEqual(decide("нужно чтобы ты до вечера отправил акт", "peer", STAMP, ZONE).decision,
                         "CREATE_TASK")

    def test_temporal_colloquial_forms_and_clock_without_false_deadline(self):
        due_day = temporal("к пятнице", STAMP, ZONE)
        self.assertEqual((due_day.precision, due_day.due is not None), ("day", True))
        due_evening = temporal("до вечера", STAMP, ZONE)
        self.assertEqual((due_evening.precision, due_evening.due), ("deadline", temporal("к 18:00", STAMP, ZONE).due))
        relative = temporal("часа через два", STAMP, ZONE)
        self.assertEqual((relative.precision, relative.due), ("approximate", STAMP + 7200))
        morning = temporal("завтра с утра", STAMP, ZONE)
        self.assertEqual(morning.precision, "approximate")
        exact = temporal("сегодня в 17:00 напиши руководителю", STAMP, ZONE)
        self.assertEqual(exact.precision, "exact")
        self.assertEqual(exact.due, temporal("сегодня в 17:00", STAMP, ZONE).due)

    def test_past_imperative_and_negated_promises(self):
        self.assertEqual(decide("в ближайшие дни пришли ответ", "peer", STAMP, ZONE).decision, "CREATE_TASK")
        self.assertEqual(decide("по возможности пришли ответ", "peer", STAMP, ZONE).decision, "CREATE_TASK")
        for text in ("я не забуду завтра отправить отчёт", "мне завтра надо не забыть забрать посылку",
                     "мне до вечера надо не забыть сверить смету"):
            self.assertEqual(decide(text, "owner", STAMP, ZONE).decision, "CREATE_TASK", text)

    def test_nominalized_adjective_objects_and_clock_colon(self):
        for text in ("завтра в 11:30 я разберу входящие, обещаю!",
                     "я к 17:00 точно оплачу проездной",
                     "завтра обязательно забронирую переговорную",
                     "в пятницу в 11:00 я напишу руководителю, обещаю!"):
            self.assertEqual(decide(text, "owner", STAMP, ZONE).decision, "CREATE_TASK", text)

    def test_immediate_local_generalization_preserves_real_tasks(self):
        for text in ("Дай мне ручку на минуту", "Убери чашку со стола", "Открой штору",
                     "Забери кружку", "Подойди сюда на секунду", "Включи вентилятор",
                     "Стельки вынямывай"):
            self.assertEqual(decide(text, "peer", STAMP, ZONE).decision, "IGNORE", text)
        for text in ("Забери посылку", "Включи голову робота", "Запиши её к врачу",
                     "Разберись с долгом", "Проверь резервные копии"):
            self.assertEqual(decide(text, "peer", STAMP, ZONE).decision, "CREATE_TASK", text)
        self.assertEqual(decide("Отметь на истории", "peer", STAMP, ZONE).decision, "IGNORE")

    def test_third_party_joint_question_social_and_sarcasm(self):
        for text in ("Петя собирается отправить отчёт завтра",
                     "они говорят, что завтра должны распечатать договор",
                     "она сегодня вечером сама должна прислать ответ"):
            d = decide(text, "peer", STAMP, ZONE)
            self.assertEqual(d.executor, "THIRD_PARTY", text)
            self.assertNotEqual(d.decision, "CREATE_TASK", text)
        for text in ("давай в пятницу созвонимся?", "мы с тобой через час сходим в кино"):
            d = decide(text, "peer", STAMP, ZONE)
            self.assertEqual((d.decision, d.executor), ("DEFER_DECISION", "JOINT"), text)
        for text in ("О, да-да, конечно, рассказывай", "Ага, три раза, жди",
                     "Крепись, всё получится", "Ну, да ладно, серьёзно?",
                     "Ну, это сарказм: конечно, завтра всё сделаю!"):
            self.assertNotEqual(decide(text, "peer", STAMP, ZONE).decision, "CREATE_TASK", text)
        self.assertEqual(decide("Просто, в пятницу в 16:00 я проверю сервер, не переживай",
                                 "peer", STAMP, ZONE).executor, "COUNTERPART")
        self.assertEqual(decide("я высплюсь на выходных", "owner", STAMP, ZONE).decision, "IGNORE")

    def test_cleanup_candidate_detects_lifecycle_report_bodies(self):
        from qa.benchmark_reminders_256 import RuntimeFixture
        f = RuntimeFixture(now=STAMP)
        try:
            chat = f.new_chat()
            item = {
                "id": "000000000abc", "owner": 11, "chat": chat, "cid": "abc",
                "mid": 1, "source_mid": 1, "part": 0, "action_key": "legacy:abc",
                "temporal_binding": "local", "source_type": "text",
                "source_message_time": STAMP - 86400, "source_author_id": chat,
                "source_sender": chat, "related_mid": None, "related_ids": [1],
                "body": "Вчера отправил накладные, всё готово", "due": None,
                "deadline": STAMP + 20 * 86400, "status": "PENDING", "intent": "instruction",
                "assignee": "owner", "source_name": "Синтетический диалог", "timezone": ZONE,
                "created_at": STAMP - 86400, "updated_at": STAMP - 86400,
                "confidence": 0.9, "revision": 1,
                "temporal": {"due": None, "end": None, "precision": "none", "expression": "", "label": "не указан"},
                "temporal_expression": "", "notified_due": None,
            }
            with f.store.db:
                f.store.memory.write(item)
            candidates = f.store.memory.cleanup_candidates(11, STAMP)
            self.assertEqual([c["id"] for c in candidates], ["000000000abc"])
            self.assertEqual(candidates[0]["cleanup_reason"], "LIFECYCLE_CONTEXT_NOT_TASK")
        finally:
            f.close()


if __name__ == "__main__":
    unittest.main()
