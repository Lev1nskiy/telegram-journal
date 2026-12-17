"""Публичные синтетические регрессии понимания речи, реальный Memory pipeline."""
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo
from unittest.mock import patch
from journal_nlp import classify,temporal
import qa.test_intelligent_memory as fixture

class LanguageTest(unittest.TestCase):
    def fixture(self):
        f=fixture.MemoryTest();f.setUp();self.addCleanup(f.doCleanups);return f

    def test_care_idiom_and_wish_do_not_become_obligations(self):
        f=self.fixture()
        for text in ('Одевайся теплее','Купи себе мозги','Береги себя','Не мёрзни','Хорошего рабочего дня, солнце','Я бы на твоём месте позвонил'):
            for sender in (11,22):f.send(text,sender=sender)
        self.assertEqual(f.tasks(),[])

    def test_explicit_care_reminder_retained_without_invented_event_time(self):
        f=self.fixture();f.send('Напомни мне завтра перед выходом одеться теплее')
        task=f.tasks()[0];self.assertEqual(task['status'],'NEEDS_CONFIRMATION');self.assertIsNone(task['due'])

    def test_indirect_request_and_discourse_prefix(self):
        for text in ('Мне нужно, чтобы ты подготовил отчёт','Слушай, подготовь отчёт','Блять, не забудь забрать документы'):
            f=self.fixture();f.send(text);self.assertEqual(len(f.tasks()),1,text)
            self.assertEqual(f.tasks()[0]['assignee'],'owner')
            self.assertEqual(classify(text,'owner').decision,'ignore')

    def test_negative_indirect_request_not_promoted(self):
        for text in ('Мне не нужно, чтобы ты подготовил отчёт','Если бы ты подготовил отчёт','Он сказал: «Мне нужно, чтобы ты подготовил отчёт»'):
            self.assertNotEqual(classify(text,'peer').decision,'create',text)

    def test_concrete_request_is_not_a_banned_word_list(self):
        for text in ('Купи мозги для учебного макета','Забери шапку из гардероба','Одень ребёнка к восьми','Не мог бы ты передать документы?'):
            self.assertEqual(classify(text,'peer').decision,'create',text)

    def test_three_actions_keep_time_only_on_last_action(self):
        f=self.fixture();f.send('Купи молоко, забери документы, позвони маме в семь')
        tasks=f.tasks();self.assertEqual(len(tasks),3)
        self.assertEqual([v['status'] for v in tasks],['PENDING','PENDING','NEEDS_CONFIRMATION'])
        self.assertTrue(all(v['due'] is None for v in tasks))

    def test_three_message_deadline_keeps_identity_and_evidence(self):
        f=self.fixture();f.send('Сделай презентацию');ident=f.tasks()[0]['id']
        f.send('Хорошо',sender=11);f.send('До 17:00 завтра')
        task=f.tasks()[0];self.assertEqual(task['id'],ident)
        self.assertEqual(task['related_ids'],[1,2,3]);self.assertEqual(task['temporal']['precision'],'deadline')

    def test_availability_reschedule_lower_bound_and_idempotence(self):
        f=self.fixture();f.send('Забери завтра заказ');ident=f.tasks()[0]['id']
        f.send('Не смогу завтра',sender=11);self.assertIsNone(f.tasks()[0]['due'])
        self.assertEqual(f.tasks()[0]['status'],'NEEDS_CONFIRMATION')
        f.send('Тогда в пятницу');f.send('Только после полтретьего дня',sender=11)
        task=f.tasks()[0];self.assertEqual(task['id'],ident);self.assertEqual(len(f.tasks()),1)
        start=datetime.fromtimestamp(task['due'],ZoneInfo('Europe/Moscow'))
        end=datetime.fromtimestamp(task['temporal']['end'],ZoneInfo('Europe/Moscow'))
        self.assertEqual((start.weekday(),start.hour,start.minute),(4,14,30));self.assertEqual(start.date(),end.date())
        self.assertEqual(task['temporal']['precision'],'interval')
        revision=task['revision'];f.send('Только после полтретьего дня',sender=11,mid=4)
        self.assertEqual(f.tasks()[0]['revision'],revision)
        f.clear();f.send('Договорились',mid=5)
        self.assertEqual(f.tasks()[0]['related_ids'],[1,2,3,4,5]);self.assertEqual(f.tasks()[0]['revision'],revision);self.assertEqual(f.jobs(),[])

    def test_two_targets_and_topic_barrier_do_not_guess(self):
        f=self.fixture();f.send('Купи молоко');f.send('Забери заказ')
        f.send('Не смогу завтра',sender=11)
        self.assertTrue(all(v['due'] is None for v in f.tasks()));self.assertEqual(len(f.tasks()),2)
        g=self.fixture();g.send('Забери заказ');g.send('Вчера гуляли у реки');g.send('Тогда в пятницу')
        self.assertIsNone(g.tasks()[0]['due'])

    def test_model_failure_preserves_deterministic_explicit_request(self):
        with patch('language_understanding_v4.model',return_value=None):
            self.assertEqual(classify('Напомни купить молоко','peer').decision,'create')
            self.assertEqual(classify('Слушай, подготовь отчёт','peer').decision,'create')

    def test_relative_couple_is_approximate_and_event_anchor_unknown(self):
        stamp=1796032800
        value=temporal('через пару часов',stamp);self.assertEqual(value.due,stamp+7200);self.assertEqual(value.precision,'approximate')
        for text in ('через два дня после встречи','после совещания','перед выходом'):
            self.assertIsNone(temporal(text,stamp).due,text)

    def test_half_day_is_not_guessed_from_tomorrow(self):
        # 2.5.7: bare colloquial clock in a task context resolves to a bounded
        # future interval; an explicit daypart remains authoritative.
        for text,precision,hour in (('полтретьего','exact',14),('завтра после полтретьего','interval',14),('завтра после трёх','interval',15)):
            value=temporal(text,1796032800)
            self.assertIsNotNone(value.due,text)
            self.assertEqual(value.precision,precision,text)
            self.assertEqual(datetime.fromtimestamp(value.due,ZoneInfo('Europe/Moscow')).hour,hour,text)
        self.assertEqual(temporal('после полтретьего дня',1796032800).precision,'interval')

    def test_colloquial_uncertainty_and_lower_bound(self):
        zone=ZoneInfo('Europe/Moscow')
        stamp=int(datetime(2026,12,4,10,0,tzinfo=zone).timestamp())
        for text in ('ближе к вечеру','к выходным'):
            value=temporal(text,stamp)
            self.assertEqual((value.precision,value.due),('unknown',None),text)
            self.assertTrue(value.expression)
        lower=temporal('не раньше трёх',stamp)
        self.assertEqual(lower.precision,'interval')
        self.assertEqual(datetime.fromtimestamp(lower.due,zone).hour,15)
        value=temporal('через пару дней',stamp)
        self.assertEqual((value.precision,value.due),('approximate',stamp+172800))
        for text,hm in (('не раньше трёх дня',(15,0)),('не раньше полтретьего дня',(14,30))):
            value=temporal(text,stamp)
            local=datetime.fromtimestamp(value.due,zone)
            self.assertEqual((value.precision,local.hour,local.minute),('interval',*hm))

    def test_next_week_keeps_the_full_calendar_window(self):
        zone=ZoneInfo('Europe/Moscow')
        stamp=int(datetime(2026,12,3,10,0,tzinfo=zone).timestamp())
        def formatted(value):return datetime.fromtimestamp(value,zone).strftime('%d.%m %H:%M')
        for phrase, start, end in (
            ('на выходных','05.12 09:00','06.12 21:00'),
            ('на следующей неделе','07.12 09:00','13.12 21:00'),
            ('на следующей неделе в пятницу','11.12 09:00','11.12 21:00'),
        ):
            value=temporal(phrase,stamp)
            self.assertEqual((formatted(value.due),formatted(value.end)),(start,end))
        self.assertIsNone(temporal('на следующей неделе в 15:00',stamp).due)

    def test_explicit_reschedule_does_not_create_a_new_task(self):
        phrase='Давай перенесём на завтра'
        decision=classify(phrase,'peer')
        self.assertEqual((decision.decision,decision.intent),('context','reschedule'))
        f=self.fixture()
        f.send(phrase)
        self.assertEqual(f.tasks(),[])
        f.send('Забери заказ послезавтра')
        before=f.tasks()[0]
        f.send(phrase)
        self.assertEqual(len(f.tasks()),1)
        self.assertEqual(f.tasks()[0]['id'],before['id'])
        self.assertLess(f.tasks()[0]['due'],before['due'])
        self.assertEqual(classify('Не раньше трёх дня','peer').intent,'reschedule')
        self.assertEqual(classify('Не перенесём задачу на завтра','peer').decision,'ignore')

    def test_original_timestamp_and_expired_window(self):
        f=self.fixture();f.send('Забери завтра заказ');due=f.tasks()[0]['due'];f.now+=3601
        f.send('Тогда в пятницу');self.assertEqual(f.tasks()[0]['due'],due)

    def test_v4_artifact_integrity_and_safe_scorer(self):
        from language_understanding_v4 import model
        candidate,threshold=model();self.assertEqual(candidate.classes,['negative','positive']);self.assertGreaterEqual(threshold,.8)
        self.assertTrue(all(len(w)<=20000 for w in candidate.weights))
