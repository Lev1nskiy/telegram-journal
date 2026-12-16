import os,time,unittest,tempfile
from pathlib import Path
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from unittest.mock import patch
from cryptography.fernet import Fernet
import bot_22_experimental as bot
from morning_briefing import MorningBriefing,WISHES


class MorningTest(unittest.TestCase):
    def setUp(self):
        self.env=patch.dict(os.environ,{'JOURNAL_MORNING_BRIEFING':'1'});self.env.start();self.addCleanup(self.env.stop)
        self.folder=tempfile.TemporaryDirectory();self.addCleanup(self.folder.cleanup)
        self.path=Path(self.folder.name)/'journal.sqlite3';self.key=Fernet.generate_key()
        self.account=bot.open_profile(self.path,self.key);self.s=self.account.store
        self.addCleanup(lambda:self.account.close())
        self.now=datetime.now(ZoneInfo('Europe/Moscow')).replace(hour=7,minute=0,second=0,microsecond=0).timestamp()
        with self.s.db:
            self.s.put(11,'owner');self.s.put(True,'conn','fixture')
            self.s.put({'mode':'active','cid':'fixture','since':0,'days':30},'ja_policy',11,22)
        self.s.db.execute('CREATE TABLE IF NOT EXISTS jr_priority(id INTEGER PRIMARY KEY,priority INTEGER,created REAL)')
        self.s.db.execute('CREATE TABLE IF NOT EXISTS jr_sends(id INTEGER PRIMARY KEY,state TEXT,run TEXT,updated REAL)')
        self.b=self.s.briefing

    def task(self,number=1,due=None,status='PENDING',**changes):
        item=dict(id=f'{number:012x}',owner=11,chat=22,cid='fixture',mid=number,source_mid=number,body='Синтетическая задача '+str(number),
            status=status,due=due,temporal={'due':due,'precision':'exact' if due else 'unknown','label':'тест'},
            deadline=max(time.time(),self.now)+10*86400,created_at=self.now-3600,updated_at=self.now-3600,revision=1,
            intent='instruction',assignee='owner',source_name='Синтетический диалог',related_ids=[number])
        item.update(changes)
        with self.s.db:self.s.memory.write(item)
        return item

    def receipt(self):return self.s.db.execute('SELECT state,job FROM jmb_daily').fetchone()
    def jobs(self):return [self.s.unpack(v[0]) for v in self.s.db.execute('SELECT job FROM queue')]

    def test_MB01_MB02_defaults_and_existing_profile(self):
        config=self.b.settings(11);self.assertTrue(config['enabled']);self.assertEqual(config['time'],'07:00');self.assertEqual(config['timezone'],'Europe/Moscow');self.assertEqual(config['days'],list(range(7)))
        self.account.close();self.account=bot.open_profile(self.path,self.key);self.s=self.account.store;self.b=self.s.briefing
        self.assertEqual(self.b.settings(11),config)

    def test_MB03_queue_once_at_seven(self):
        self.b.schedule(11,self.now-1);self.assertIsNone(self.receipt())
        self.b.schedule(11,self.now);self.b.schedule(11,self.now+25)
        self.assertEqual(self.receipt()[0],'QUEUED');self.assertEqual(len(self.jobs()),1)
        self.assertNotIn('Синтетическая задача',str(self.jobs()))

    def test_MB04_empty_greeting_without_empty_groups(self):
        card=self.b.render(11,self.now)
        self.assertIn('Невыполненных задач нет',card.text);self.assertNotIn('Просроченные — 0',card.text)
        self.assertGreaterEqual(len(set(WISHES)),40)

    def test_MB05_MB06_MB07_MB08_group_order_and_sort(self):
        for n,due in enumerate((self.now-86400,self.now+3600,self.now+1800,self.now+86400,None),1):self.task(n,due)
        text=self.b.render(11,self.now).text
        self.assertLess(text.index('Просроченные'),text.index('На сегодня'));self.assertLess(text.index('На сегодня'),text.index('Предстоящие'));self.assertLess(text.index('Предстоящие'),text.index('Без срока'))
        self.assertLess(text.index('задача 3'),text.index('задача 2'))

    def test_MB09_MB10_completed_cancelled_and_candidates_excluded(self):
        for n,status in enumerate(('COMPLETED','CANCELLED','NEEDS_CONFIRMATION'),1):self.task(n,status=status)
        self.assertIn('Невыполненных задач нет',self.b.render(11,self.now).text)

    def test_MB11_large_list_compact_and_honest_remaining(self):
        for n in range(1,101):self.task(n)
        text=self.b.render(11,self.now).text
        self.assertIn('100 открытых',text);self.assertIn('ещё 88',text);self.assertLess(len(text.encode('utf-16-le'))//2,3900)

    def test_MB12_time_setting_recomputes_schedule(self):
        self.b.update(11,time='08:00');self.b.schedule(11,self.now);self.assertIsNone(self.receipt())
        self.b.schedule(11,self.now+3600);self.assertEqual(self.receipt()[0],'QUEUED')

    def test_MB13_timezone_does_not_use_host_or_language(self):
        self.b.update(11,timezone='UTC');self.b.schedule(11,self.now);self.assertIsNone(self.receipt())
        self.b.schedule(11,self.now+3*3600);self.assertEqual(self.receipt()[0],'QUEUED')
        with self.assertRaises(ValueError):self.b.update(11,timezone='Unknown/Nowhere')

    def test_MB14_disabled_does_not_touch_tasks(self):
        task=self.task();self.b.update(11,enabled=False);self.b.schedule(11,self.now)
        self.assertIsNone(self.receipt());self.assertEqual(self.s.memory.get_task(11,task['id'])['body'],task['body'])

    def test_MB15_restart_keeps_daily_idempotence(self):
        self.b.schedule(11,self.now);self.s.db.commit();self.account.close();self.account=bot.open_profile(self.path,self.key);self.s=self.account.store;self.b=self.s.briefing
        self.b.schedule(11,self.now+30);self.assertEqual(len(self.jobs()),1)

    def test_MB16_no_llm_dependency(self):
        with patch.dict(os.environ,{'JOURNAL_INTELLIGENCE_MODE':'DISABLED'}):self.b.schedule(11,self.now)
        self.assertEqual(self.receipt()[0],'QUEUED')

    def test_MB17_known_rate_limit_keeps_same_job(self):
        self.b.schedule(11,self.now);job=self.receipt()[1]
        with self.s.db:self.b.finish(job,bot.ApiError(429,retry=10),True)
        self.b.schedule(11,self.now+20);self.assertEqual(self.receipt(),('QUEUED',job));self.assertEqual(len(self.jobs()),1)

    def test_MB18_late_window_boundaries(self):
        self.b.schedule(11,self.now+3*3600);self.assertIsNone(self.receipt())
        self.b.schedule(11,self.now+3*3600-1);self.assertEqual(self.receipt()[0],'QUEUED')

    def test_MB20_foreign_owner_and_revoked_tasks(self):
        task=self.task()
        with self.assertRaises(ValueError):self.b.render(33,self.now)
        with self.s.db:self.s.put({'mode':'off'},'ja_policy',11,22)
        self.assertNotIn(task['body'],self.b.render(11,self.now).text)

    def test_MB21_unknown_has_no_new_job(self):
        self.b.schedule(11,self.now);job=self.receipt()[1]
        with self.s.db:self.b.finish(job,bot.ApiError(503,category='timeout'),True)
        self.b.schedule(11,self.now+30);self.assertEqual(self.receipt(),('UNKNOWN',job));self.assertEqual(len(self.jobs()),1)

    def test_MB22_preview_does_not_consume_day(self):
        self.task();self.b.render(11,self.now,preview=True);self.assertIsNone(self.receipt())
        self.b.schedule(11,self.now);self.assertEqual(self.receipt()[0],'QUEUED')

    def test_MB23_build_reads_current_task_state(self):
        item=self.task();self.b.schedule(11,self.now);marker=self.jobs()[0][1]['_morning_briefing']
        with self.s.db:item['status']='COMPLETED';self.s.memory.write(item)
        with patch('morning_briefing.time.time',return_value=self.now):built=self.b.build(11,marker)
        self.assertIn('Невыполненных задач нет',built[1]['text']);self.assertNotIn(item['body'],built[1]['text'])

    def test_MB24_old_days_do_not_accumulate(self):
        self.b.schedule(11,self.now-3*86400);self.b.schedule(11,self.now)
        self.assertEqual(len(self.jobs()),1)
        self.assertEqual(self.s.db.execute('SELECT count(*) FROM jmb_daily').fetchone()[0],2)

    def test_settings_validation_and_daily_greeting_rotation(self):
        for change in ({'time':'24:00'},{'days':[7]},{'late_minutes':0},{'enabled':'yes'}):
            with self.assertRaises(ValueError):self.b.update(11,**change)
        one=self.b.render(11,self.now).text;two=self.b.render(11,self.now+86400).text
        self.assertNotEqual(one.split('\n')[1],two.split('\n')[1])

    def test_calendar_next_slot_respects_dst_and_selected_weekdays(self):
        s=self.b.update(11,timezone='Europe/Berlin',time='07:00',days=[0])
        saturday=datetime(2027,3,27,8,tzinfo=ZoneInfo('Europe/Berlin')).timestamp()
        following=datetime.fromtimestamp(self.b.next_slot(saturday,s),ZoneInfo('Europe/Berlin'))
        self.assertEqual((following.day,following.hour,following.weekday()),(29,7,0))
        self.assertNotEqual(following.timestamp()-saturday,47*3600)

    def test_late_window_does_not_leak_into_next_local_day(self):
        s=self.b.update(11,time='23:30',late_minutes=180)
        now=datetime.fromtimestamp(self.now,ZoneInfo('Europe/Moscow')).replace(hour=23,minute=30).timestamp()
        _,start,end=self.b.slot(now,s);self.assertEqual(end-start,1800)

    def test_adversarial_html_is_bounded_and_expired_links_rebuilt(self):
        for n in range(1,14):self.task(n,body='&<>😀'*200)
        card=self.b.render(11,self.now);self.assertLess(len(card.text.encode('utf-16-le'))//2,3900)
        date=datetime.fromtimestamp(self.now,ZoneInfo('Europe/Moscow')).date().isoformat()
        cache=self.s.get('briefing_links',11,date)
        self.s.forget('ui_card',11,cache['tasks'])
        self.assertTrue(self.b.links(11,date));self.assertNotEqual(self.s.get('briefing_links',11,date)['tasks'],cache['tasks'])
