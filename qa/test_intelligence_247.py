"""Live-QA-derived regressions through encrypted profiles, task storage and outbox.

VoiceProfile.complete uses a supplied transcript: these are not real Groq ASR
or client rendering tests. Independent phrasing is kept separate from fixtures.
"""
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo
from qa import test_cross_message_v3 as cf
from journal_nlp import temporal
from journal_renderer import edit_card
from search_matching import rank
from archive_search import normalize


class TimeV4Test(unittest.TestCase):
    stamp=int(datetime(2026,12,1,9,tzinfo=ZoneInfo('Europe/Moscow')).timestamp())

    def test_colloquial_control_clocks(self):
        cases={'полвторого дня':(13,30),'полтретьего ночи':(2,30),'полседьмого вечера':(18,30),
               'без пятнадцати восемь утра':(7,45),'четверть третьего дня':(14,15),
               'без десяти пять вечера':(16,50),'пол первого дня':(12,30),'без четверти семь вечера':(18,45)}
        for phrase,expected in cases.items():
            with self.subTest(phrase=phrase):
                when=temporal('завтра в '+phrase,self.stamp)
                self.assertIsNotNone(when.due)
                local=datetime.fromtimestamp(when.due,ZoneInfo('Europe/Moscow'))
                self.assertEqual((local.day,local.hour,local.minute),(2,*expected))

    def test_all_ordinal_half_hours_and_asr_spacing(self):
        from russian_time import ORDINALS
        for word,number in ORDINALS.items():
            for join in ('',' '):
                when=temporal('завтра пол'+join+word+' дня',self.stamp)
                local=datetime.fromtimestamp(when.due,ZoneInfo('Europe/Moscow'))
                self.assertEqual((local.hour,local.minute),((number-1)%12+12,30))

    def test_relative_is_anchored_to_event(self):
        for phrase,delta in [('через полчаса',1800),('через полтора часа',5400),('через четверть часа',900)]:
            self.assertEqual(temporal(phrase,self.stamp).due,self.stamp+delta)

    def test_ambiguity_and_vague_windows_do_not_invent_clock(self):
        # 2.5.7: explicitly listed colloquial clocks («в полвторого»,
        # «полтретьего», «после обеда») resolve to a bounded nearest future
        # interpretation; genuinely vague phrases still never invent a clock.
        for phrase in ('к обеду','под вечер','ближе к ночи','в начале шестого'):
            when=temporal(phrase,self.stamp);self.assertIsNone(when.due,phrase);self.assertEqual(when.precision,'unknown')
        for phrase,expected in (('полвторого',(13,30)),('завтра полтретьего',(14,30))):
            when=temporal(phrase,self.stamp);self.assertIsNotNone(when.due,phrase)
            local=datetime.fromtimestamp(when.due,ZoneInfo('Europe/Moscow'))
            self.assertEqual((local.hour,local.minute),expected)
        afternoon=temporal('после обеда',self.stamp)
        self.assertEqual(afternoon.precision,'approximate');self.assertIsNotNone(afternoon.due)


class PipelineV4Test(unittest.TestCase):
    fixture=cf.CrossMessageTest.fixture
    feed=cf.CrossMessageTest.feed
    def test_live_task_count_and_deadline_matrix(self):
        cases=[('Купи молоко, отправь документы, оплати интернет',3,[False]*3),
               ('Купи молоко отправь документы оплати интернет',3,[False]*3),
               ('Купи молоко пришли документы оплати интернет',3,[False]*3),
               ('Купи молоко. Отправь документы. Оплати интернет',3,[False]*3),
               ('Купи мидии, отправь документы завтра в 15:00, оплати квартиру',3,[False,True,False]),
               ('Купи молоко и хлеб, потом отправь документы',2,[False]*2),
               ('Купи молоко, хлеб и яйца',1,[False]),
               ('Сходи в магазин и купи молоко',1,[False]),
               ('Завтра купи молоко и отправь документы',2,[True,True])]
        for source in ('text','voice'):
            for text,count,dated in cases:
                with self.subTest(source=source,text=text):
                    f=self.fixture()
                    try:
                        self.feed(f,text,source,1);tasks=f.tasks()
                        self.assertEqual(len(tasks),count)
                        self.assertEqual([bool(t['due']) for t in tasks],dated)
                        ids=[t['id'] for t in tasks];self.feed(f,text,'text',1)
                        self.assertEqual([t['id'] for t in f.tasks()],ids)
                    finally:f.doCleanups()

    def test_live_bare_and_colloquial_refinements_all_source_pairs(self):
        for first in ('text','voice'):
            for second in ('text','voice'):
                for phrase,hour,minute in [('Завтра в 15:00',15,0),('Завтра в полтретьего дня',14,30)]:
                    with self.subTest(first=first,second=second,phrase=phrase):
                        f=self.fixture()
                        try:
                            self.feed(f,'Отправь документы',first,1);ident=f.tasks()[0]['id'];f.clear();f.now+=5
                            self.feed(f,phrase,second,2);tasks=f.tasks();self.assertEqual(len(tasks),1)
                            self.assertEqual(tasks[0]['id'],ident)
                            self.assertIsNotNone(tasks[0]['due'])
                            local=datetime.fromtimestamp(tasks[0]['due'],ZoneInfo('Europe/Moscow'))
                            self.assertEqual((local.day,local.hour,local.minute),(2,hour,minute))
                            self.assertEqual(f.memory.pending(11)[0]['due'],tasks[0]['due'])
                            self.assertIn('Срок задачи обновлён',f.jobs()[0][1]['text'])
                        finally:f.doCleanups()

    def test_colloquial_refinement_out_of_order(self):
        f=self.fixture();f.voice_event(mid=1);one=f.claim();f.now+=5;f.voice_event(mid=2);two=f.claim()
        with f.store.db:f.voice.complete(two[0],two[1],'Завтра в полтретьего дня','GOOD',f.now)
        self.assertFalse(f.tasks())
        with f.store.db:f.voice.complete(one[0],one[1],'Отправь документы','GOOD',f.now)
        self.assertEqual(len(f.tasks()),1);self.assertIsNotNone(f.tasks()[0]['due'])
        local=datetime.fromtimestamp(f.tasks()[0]['due'],ZoneInfo('Europe/Moscow'))
        self.assertEqual((local.day,local.hour,local.minute),(2,14,30))


class ReadableEditTest(unittest.TestCase):
    def test_every_legacy_mode_has_two_complete_versions(self):
        old=dict(message_text='Встречаемся сегодня в 15:00.',sent_at=100,sender_name='Автор',text_entities=[])
        new=dict(old,message_text='Встречаемся завтра в 18:00.',edited_at=200)
        for mode in ('detailed','inline','compact'):
            card=edit_card(old,new,mode=mode)
            self.assertIn(old['message_text'],card.text);self.assertIn(new['message_text'],card.text)
            self.assertNotIn('<s>',card.text);self.assertNotIn('<u>',card.text);self.assertNotIn('Изменений:',card.text)


class FuzzyV2Test(unittest.TestCase):
    def test_typo_layout_and_space_controls(self):
        for query,body in [('докумнты','Отправь документы'),('встрча','Встреча завтра'),('молко','Купи молоко'),
                           ('опалтить','Оплатить интернет'),('ljrevtyns','Документы готовы'),('доку менты','Документы готовы'),
                           ('ктор','Этот котр здесь')]:
            self.assertIsNotNone(rank(query,body,normalize(body)),query)

    def test_short_tokens_and_unrelated_results_are_not_fuzzy(self):
        self.assertIsNone(rank('кот','Кит плывёт',normalize('Кит плывёт')))
        self.assertIsNone(rank('докумнты','Молоко и яйца',normalize('Молоко и яйца')))
        self.assertIsNone(rank('докумнты','Документы',normalize('Документы'),mode='exact'))

if __name__=='__main__':unittest.main()
