import unittest
from unittest.mock import patch

from journal_nlp import Decision, classify
from memory_eligibility import eligibility
from qa import test_intelligent_memory as fixture


class NarrationTest(unittest.TestCase):
    def account(self):
        account = fixture.MemoryTest()
        account.setUp()
        self.addCleanup(account.doCleanups)
        return account

    def test_report_rejects_suggestion_even_when_the_model_is_certain(self):
        text = "Кореш показывал ульи и рои на планшете"
        suggestion = Decision("instruction", "owner", text, .999, "create")
        for mode in ("strict", "balanced", "extended"):
            with patch("journal_classifier.model") as model:
                model.return_value.predict.return_value = ("instruction", .999)
                self.assertEqual(classify(text, "peer", mode=mode).decision, "ignore")
                self.assertEqual(eligibility(text, "peer", suggestion, mode).decision, "ignore")
                model.assert_not_called()

    def test_business_replay_and_voice_do_not_create_a_task_or_notification(self):
        account = self.account()
        for source in ("text", "voice"):
            mid = account.send("Нам показывали пилы и печи на выставке", source_type=source)
            account.send("Нам показывали пилы и печи на выставке", mid=mid, source_type=source)
        self.assertEqual(account.tasks(), [])
        self.assertEqual(account.jobs(), [])

    def test_ambiguity_is_resolved_by_clause_and_assignee(self):
        account = self.account()
        account.send("С утра пришли строители")
        account.send("Нас встретил кладовщик; пришли ему ведомость")
        account.send("Груз уже лежал на складе; я заберу накладную завтра", sender=11)
        self.assertCountEqual(
            [row["body"] for row in account.tasks()],
            ["пришли ему ведомость", "я заберу накладную"],
        )

    def test_coordinated_reports_do_not_lose_their_subject_on_split(self):
        account = self.account()
        account.send("С команды ушли зрители и пришли дежурные")
        account.send("Дежурные ушли со сцены; пришли зрителям фотографии")
        self.assertEqual([row["body"] for row in account.tasks()], ["пришли зрителям фотографии"])

    def test_past_report_does_not_bind_a_date_to_the_current_task(self):
        account = self.account()
        task_message = account.send("Проверь заказ")
        before = account.tasks()[0]
        account.clear()
        account.send("Накладные пришли вчера в 18:00", reply_to_message={
            "message_id": task_message, "chat": {"id": 22},
        })
        self.assertEqual(account.tasks(), [before])
        self.assertEqual(account.jobs(), [])

    def test_report_preserves_separate_ambiguous_imperative_and_joint_agreement(self):
        account = self.account()
        account.send("Вода прибыла к шлюзу; перекрой дальние ворота")
        self.assertEqual(account.tasks()[0]["body"], "перекрой дальние ворота")
        plan = classify("Мы договорились вместе проверить задвижку завтра", "peer")
        self.assertEqual(plan.reason, "EXPLICIT_JOINT_AGREEMENT")

    def test_modifier_is_not_mistaken_for_the_subject_of_an_instruction(self):
        account = self.account()
        account.send("Из фотолаборатории пришли белые конверты без марок")
        account.send("Пришли белые конверты в фотолабораторию")
        self.assertEqual([row["body"] for row in account.tasks()], ["Пришли белые конверты в фотолабораторию"])
