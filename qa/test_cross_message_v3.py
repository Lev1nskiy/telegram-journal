"""Real encrypted SQLite + outbox/VoiceProfile completion, not real cloud ASR."""
import unittest
from datetime import datetime,timezone
from zoneinfo import ZoneInfo
from qa import test_voice_intelligence as vf
from memory_context_v3 import CrossMessageContext

class CrossMessageTest(unittest.TestCase):
 def fixture(self):
  f=vf.VoiceProfileTest('test_success_same_memory_source_and_dedup');f.setUp();self.addCleanup(f.doCleanups)
  f.now=int(datetime(2026,12,1,6,tzinfo=timezone.utc).timestamp())
  with f.store.db:
   for chat in (22,33):
    f.store.put({'mode':'active','cid':'abc','since':f.now-1,'days':30},'ja_policy',11,chat)
    f.store.put(f.now-1,'memory_enabled',11,chat)
  f.prepare();f.clear();return f
 def feed(self,f,text,source,mid,sender=22,**extra):
  if source=='text':f.send(text,mid=mid,sender=sender,**extra);return
  f.voice_event(mid=mid,sender=sender,**extra);job=f.claim();self.assertIsNotNone(job)
  with f.store.db:self.assertTrue(f.voice.complete(job[0],job[1],text,'GOOD',f.now))
 def assert_due(self,f,hour,day=2):
  rows=f.tasks();self.assertEqual(len(rows),1);t=rows[0]
  local=datetime.fromtimestamp(t['due'],ZoneInfo('Europe/Moscow'))
  self.assertEqual((local.day,local.hour,local.minute),(day,hour,0));self.assertEqual(t['status'],'SCHEDULED')
  self.assertEqual(f.store.get('memory_pending',11)[0]['due'],t['due'])
 def test_all_text_voice_combinations_preserve_task_and_update_scheduler(self):
  for first in ('text','voice'):
   for second in ('text','voice'):
    with self.subTest(first=first,second=second):
     f=self.fixture();self.feed(f,'Скинь документы по проекту',first,1);ident=f.tasks()[0]['id'];f.clear()
     f.now+=10;self.feed(f,'Только завтра до трёх часов дня',second,2)
     self.assert_due(f,15);self.assertEqual(f.tasks()[0]['id'],ident)
     self.assertEqual(len(f.jobs()),1);self.assertIn('Срок задачи обновлён',f.jobs()[0][1]['text']);f.doCleanups()
 def test_named_refinement_of_one_multitask_action_only(self):
  f=self.fixture();self.feed(f,'Купи продукты скинь документы оплати интернет','voice',1);ids=[t['id'] for t in f.tasks()]
  f.now+=5;self.feed(f,'Документы нужны завтра к трём','voice',2)
  rows=f.tasks();self.assertEqual([t['id'] for t in rows],ids);self.assertEqual([bool(t['due']) for t in rows],[False,True,False])
  self.assertEqual(datetime.fromtimestamp(rows[1]['due'],ZoneInfo('Europe/Moscow')).hour,15)
 def test_asr_reverse_completion_and_restart_replays_only_later_refinement(self):
  f=self.fixture();f.voice_event(mid=1);one=f.claim();f.now+=5;f.voice_event(mid=2);two=f.claim()
  with f.store.db:f.voice.complete(two[0],two[1],'Только завтра до трёх часов дня','GOOD',f.now)
  self.assertEqual(f.tasks(),[])
  config=f.voice.config;f.account.close();f.open();f.voice=f.store.voice;f.voice.config=config
  with f.store.db:f.voice.complete(one[0],one[1],'Скинь документы по проекту','GOOD',f.now)
  self.assert_due(f,15);self.assertEqual(len(f.tasks()),1)
  self.assertFalse(f.voice.complete(one[0],one[1],'Скинь документы по проекту','GOOD',f.now))
 def test_replay_is_idempotent_and_content_refinement_is_independent(self):
  f=self.fixture();self.feed(f,'Скинь документы по проекту','text',1);ident=f.tasks()[0]['id'];f.now+=5
  self.feed(f,'Только в PDF','voice',2);self.assertIn('PDF',f.tasks()[0]['body']);f.clear();rev=f.tasks()[0]['revision']
  self.feed(f,'Только в PDF','text',2);self.assertEqual(f.tasks()[0]['revision'],rev);self.assertEqual(f.jobs(),[])
  self.assertEqual(f.tasks()[0]['id'],ident)
 def test_ambiguity_topic_shift_and_no_target_never_create_task(self):
  f=self.fixture();f.send('Только завтра до трёх часов дня',mid=1);self.assertEqual(f.tasks(),[])
  f.send('Купи продукты скинь документы',mid=2);f.clear();f.now+=2;f.send('Только завтра до трёх часов дня',mid=3)
  self.assertTrue(all(t['due'] is None for t in f.tasks()));self.assertEqual(f.jobs(),[])
  g=self.fixture();g.send('Скинь документы',mid=1);g.send('Мы вчера гуляли у реки',mid=2);g.clear();g.send('Завтра в 15:00',mid=3)
  self.assertIsNone(g.tasks()[0]['due']);self.assertEqual(g.jobs(),[])
  g.send('Хорошо',sender=11,mid=4);self.assertIsNone(g.tasks()[0]['due']);self.assertEqual(g.jobs(),[])
 def test_cross_dialog_access_retention_and_deleted_pending_fragment(self):
  f=self.fixture();f.voice_event(mid=1);one=f.claim();f.now+=3;f.send('Завтра в 15:00',mid=2)
  f.send('',kind='deleted_business_messages',message_ids=[2],mid=3)
  with f.store.db:f.voice.complete(one[0],one[1],'Передай документы','GOOD',f.now)
  self.assertIsNone(f.tasks()[0]['due'])
  f.send('Завтра в 15:00',sender=33,chat=33,mid=4);self.assertIsNone(f.tasks()[0]['due'])
  f.command('/archive_delete 22');self.assertIsNone(f.store.get('memory_cross_v3',11,22))
  self.assertEqual(f.tasks(),[])
 def test_original_time_across_midnight_and_timezone(self):
  for zone in ('Europe/Moscow','Asia/Yekaterinburg'):
   f=self.fixture();f.command('/timezone '+zone)
   f.now=int(datetime(2026,12,1,23,58,tzinfo=ZoneInfo(zone)).timestamp())
   self.feed(f,'Передай документы','text',1);f.now+=30;f.voice_event(mid=2);job=f.claim();sent=f.now;f.now+=180
   with f.store.db:f.voice.complete(job[0],job[1],'Только завтра до трёх часов дня','GOOD',f.now)
   due=datetime.fromtimestamp(f.tasks()[0]['due'],ZoneInfo(zone));self.assertEqual((due.day,due.hour),(2,15));f.doCleanups()
 def test_reschedule_clear_cancel_and_scheduler_delivery(self):
  f=self.fixture();f.send('Передай документы завтра в 15:00',mid=1);ident=f.tasks()[0]['id'];f.now+=1
  f.send('Лучше в 18:00',mid=2);self.assert_due(f,18);self.assertEqual(f.tasks()[0]['id'],ident)
  f.send('Без срока',mid=3);self.assertIsNone(f.tasks()[0]['due']);self.assertFalse(f.store.get('memory_pending',11))
  f.send('Через два часа',mid=4);self.assertEqual(f.tasks()[0]['due'],f.now+7200)
  f.send('Отбой',mid=5);self.assertEqual(f.tasks()[0]['status'],'CANCELLED')
  f.now+=7201;f.clear();f.memory.step(f.now);self.assertEqual(f.jobs(),[])

 def test_weekday_absolute_date_and_clock_only_keep_correct_calendar(self):
  f=self.fixture();f.send('Передай документы завтра в 18:00',mid=1)
  f.send('Лучше в пятницу к трём',mid=2)
  self.assert_due(f,15,day=4)
  f.send('До 17:00',mid=3);self.assert_due(f,17,day=4)
  f.send('Только 15 декабря в 16:00',mid=4);self.assert_due(f,16,day=15)

 def test_expired_context_and_low_quality_cannot_modify_task(self):
  f=self.fixture();f.send('Передай документы',mid=1);f.clear();f.now+=3601
  f.send('Только завтра в 15:00',mid=2);self.assertIsNone(f.tasks()[0]['due'])
  g=self.fixture();g.send('Передай документы',mid=1);g.voice_event(mid=2);job=g.claim();g.clear()
  with g.store.db:g.voice.complete(job[0],job[1],'Только завтра в 15:00','NEEDS_CONFIRMATION',g.now)
  self.assertIsNone(g.tasks()[0]['due']);self.assertEqual(g.jobs(),[])

 def test_protected_reply_never_cached_or_applied(self):
  f=self.fixture();f.send('Передай документы',mid=1);f.clear()
  reply={'message_id':1,'chat':{'id':22},'business_connection_id':'abc','has_protected_content':True,'text':'protected fixture'}
  f.send('Только завтра в 15:00',mid=2,reply_to_message=reply)
  self.assertIsNone(f.tasks()[0]['due']);self.assertNotIn('protected fixture',str(f.store.get('memory_cross_v3',11,22)))

if __name__=='__main__':unittest.main()
