"""P0 Multitask/temporal binding through real encrypted profile handlers and voice adapter."""
from datetime import datetime,timezone
from zoneinfo import ZoneInfo
import unittest
from qa import test_intelligent_memory as mf
from qa import test_voice_intelligence as vf
from memory_multitask import clauses
from journal_nlp import temporal

CASES=[
 ('Купи продукты скинь отчёт оплати интернет',3,[False,False,False]),
 ('Купи продукты, отправь отчёт завтра в 15:00, оплати интернет',3,[False,True,False]),
 ('Сегодня в 12 купи продукты, завтра к 15 отправь отчёт, в пятницу оплати интернет',3,[True,True,True]),
 ('До пятницы выполни все три задачи: купи продукты, отправь отчёт и оплати интернет',3,[True,True,True]),
 ('Купи продукты отправь отчёт оплати интернет в три часа',3,[False,False,False]),
 ('Купи молоко, хлеб и яйца',1,[False]),
 ('Отправь PDF и презентацию',1,[False]),
 ('Сходи в магазин, чтобы купить продукты',1,[False]),
 ('Сходи нахуй, завтра отправь отчёт, может ещё подумаю',1,[True]),
 ('Купи продукты не отправляй отчёт оплати интернет',2,[False,False]),
 ('Проверь сервер, забери документы, купи продукты, оплати интернет, напиши преподавателю',5,[False]*5),
 ('Пока не решил; отправь документы завтра; купи молоко',2,[True,False]),
 ('Он сказал: купи продукты оплати интернет',0,[]),
 ('Если бы я купил продукты и оплатил интернет',0,[]),
]


class MultitaskRuntimeTest(unittest.TestCase):
 def fixture(self,voice=False):
  f=(vf.VoiceProfileTest if voice else mf.MemoryTest)('test_success_same_memory_source_and_dedup' if voice else 'test_undated_request_owner_commitment_and_peer_delegation')
  f.setUp();self.addCleanup(f.doCleanups)
  # 30 November, 09:00 MSK: today's noon is a future time.
  f.now=int(datetime(2026,11,30,6,tzinfo=timezone.utc).timestamp())
  with f.store.db:
   for chat in (22,33):
    f.store.put({'mode':'active','cid':'abc','since':f.now-1,'days':30},'ja_policy',11,chat)
    f.store.put(f.now-1,'memory_enabled',11,chat)
  if voice:f.prepare()
  f.clear();return f

 def test_required_text_voice_matrix_with_independent_deadlines(self):
  for voice in (False,True):
   for text,count,scheduled in CASES:
    with self.subTest(voice=voice,text=text):
     f=self.fixture(voice)
     if voice:
      f.voice_event(mid=20);job=f.claim();self.assertIsNotNone(job)
      with f.store.db:self.assertTrue(f.voice.complete(job[0],job[1],text,'GOOD',f.now))
     else:f.send(text,mid=20)
     rows=f.tasks();self.assertEqual(len(rows),count)
     self.assertEqual([bool(t['due']) for t in rows],scheduled)
     self.assertEqual(len({t['id'] for t in rows}),count)
     self.assertTrue(all(t['source_type']==('voice' if voice else 'text') for t in rows))
     if 'завтра в 15:00' in text:
      due=next(t['due'] for t in rows if t['due']);d=datetime.fromtimestamp(due,ZoneInfo('Europe/Moscow'))
      self.assertEqual((d.day,d.hour,d.minute),(1,15,0))
     f.doCleanups()

 def test_deadline_not_leaked_to_sibling_actions_for_either_author(self):
  for sender,text in [(22,'Купи продукты, отправь отчёт завтра в 15:00, оплати интернет'),
                      (11,'Куплю продукты, отправлю отчёт завтра в 15:00, оплачу интернет')]:
   f=self.fixture();f.send(text,sender=sender,mid=1);rows=f.tasks()
   self.assertEqual(len(rows),3);self.assertEqual([bool(t['due']) for t in rows],[False,True,False]);f.doCleanups()

 def test_voice_pragmatics_and_uncertain_compound_share_text_admission(self):
  for sender,text in [(22,'Проваливай к черту'),(11,'Как-нибудь перезагружу резервный роутер'),
                       (11,'Может отправлю документы'),(22,'Ну слушай это смешно'),
                       (11,'Не обещаю, но закажу тестовый датчик завтра'),
                       (22,'В фильме сказали: перезапусти сервер завтра'),(22,'Ну давай, до связи')]:
   f=self.fixture(True);f.voice_event(mid=20,sender=sender);job=f.claim()
   with f.store.db:self.assertTrue(f.voice.complete(job[0],job[1],text,'GOOD',f.now))
   self.assertEqual(f.tasks(),[],text);self.assertEqual(f.jobs(),[],text);f.doCleanups()

 def test_separate_lifecycle_and_repeat_restart(self):
  f=self.fixture();text='Купи продукты скинь отчёт оплати интернет';f.send(text,mid=1);rows=f.tasks();ids=[i['id'] for i in rows]
  f.command('/task_done '+ids[0]);f.command('/task_cancel '+ids[1])
  self.assertEqual([i['status'] for i in f.tasks()],['COMPLETED','CANCELLED','PENDING'])
  f.account.close();f.open();f.send(text,mid=1)
  self.assertEqual([i['id'] for i in f.tasks()],ids)
  f.command('/task_delete '+ids[0]);self.assertEqual(len(f.tasks()),2)

 def test_edit_punctuation_deadline_add_remove_preserves_ids(self):
  f=self.fixture();f.send('Купи продукты скинь отчёт',mid=1);ids=[i['id'] for i in f.tasks()]
  f.send('Купи продукты, скинь отчёт',mid=1,kind='edited_business_message',edit_date=f.now)
  self.assertEqual([i['id'] for i in f.tasks()],ids)
  f.send('Купи продукты, скинь отчёт завтра в 15:00, оплати интернет',mid=1,kind='edited_business_message',edit_date=f.now)
  self.assertEqual(len(f.tasks()),3);self.assertEqual([i['id'] for i in f.tasks()][:2],ids)
  self.assertEqual([bool(i['due']) for i in f.tasks()],[False,True,False])
  f.send('Купи продукты, оплати интернет',mid=1,kind='edited_business_message',edit_date=f.now)
  state={i['id']:i['status'] for i in f.tasks()};self.assertEqual(state[ids[1]],'CANCELLED');self.assertEqual(state[ids[0]],'PENDING')

 def test_source_deletion_removes_all_independent_actions(self):
  f=self.fixture();f.send('Купи продукты отправь отчёт оплати интернет',mid=1)
  f.send('',kind='deleted_business_messages',message_ids=[1]);self.assertEqual(f.tasks(),[])

 def test_explicit_shared_scope_and_ambiguous_scope_are_marked(self):
  f=self.fixture();f.send(CASES[3][0],mid=1)
  self.assertTrue(all(i['temporal_binding']=='shared' for i in f.tasks()))
  self.assertEqual(len({i['due'] for i in f.tasks()}),1)
  f=self.fixture();f.send(CASES[4][0],mid=1)
  self.assertTrue(all(i['due'] is None and i['temporal_binding']=='ambiguous' for i in f.tasks()))

 def test_spoken_hour_relative_time_and_timezone_once(self):
  stamp=int(datetime(2026,11,30,6,tzinfo=timezone.utc).timestamp())
  for zone in ('Europe/Moscow','Asia/Yekaterinburg'):
   t=temporal('в три часа дня',stamp,zone);expected=datetime(2026,11,30,15,tzinfo=ZoneInfo(zone))
   self.assertEqual(t.due,int(expected.timestamp()))
   self.assertEqual(temporal('через два часа',stamp,zone).due,stamp+7200)
   self.assertEqual(temporal('завтра к пятнадцати',stamp,zone).due,int(datetime(2026,12,1,15,tzinfo=ZoneInfo(zone)).timestamp()))

if __name__=='__main__':unittest.main()
