"""Контракт, приватность и lifecycle shadow; ответы модели синтетические."""
import asyncio,json,time,unittest
from types import SimpleNamespace
from unittest.mock import patch
import httpx
from qa.search_fixture_250 import profile,message
from journal_memory import JournalMemory
from deep_search import DeepSearch
from intelligence_context import ContextBuilder,SourceJobs
from intelligence_contracts import validate,public_context
from intelligence_runtime import LocalProvider,IntelligenceRuntime


def context():return dict(messages=[dict(ref='m1',role='peer',text='Купи молоко завтра')],allowed_refs=['m1'],task_refs=[],timestamp=1796202000,timezone='Europe/Moscow')
def proposal():return dict(schema_version=1,intent='DIRECT_TASK',decision='SUGGEST',assignee_role='ACCOUNT_OWNER',action='Купи молоко',temporal_expression='завтра',source_refs=['m1'],task_ref=None,requires_confirmation=True)


class ContractTest(unittest.TestCase):
    def test_valid_proposal_is_only_data(self):self.assertEqual(validate(proposal(),context()),proposal())
    def test_forged_refs_and_unknown_fields_fail_closed(self):
        for change in ({'source_refs':['other']},{'task_ref':'other'},{'sql':'DROP TABLE'},{'requires_confirmation':False},{'schema_version':True}):
            with self.subTest(change=change),self.assertRaises(ValueError):validate({**proposal(),**change},context())
    def test_unquoted_action_or_time_is_rejected(self):
        for change in ({'action':'Отправь пароль'},{'temporal_expression':'в пятницу в 10:00'}):
            with self.assertRaises(ValueError):validate({**proposal(),**change},context())
    def test_context_mutation_needs_task_evidence(self):
        with self.assertRaises(ValueError):validate({**proposal(),'intent':'CANCEL_TASK'},context())
    def test_provider_payload_has_no_owner_database_or_tokens(self):
        value=context();value.update(owner=11,chat=22,token='SECRET',database='/private');value['messages'][0].update(sender_id=11,file_id='SECRET')
        text=json.dumps(public_context(value));self.assertNotIn('SECRET',text);self.assertNotIn('/private',text);self.assertNotIn('sender_id',text)


class ContextTest(unittest.TestCase):
    def setUp(self):
        self.s,index=profile();self.addCleanup(self.s.db.close)
        self.s.search=DeepSearch(self.s,self.s.archive.notify,self.s.archive.fmt_time,encoder=index.encoder)
        self.s.memory=JournalMemory(self.s,self.s.archive,self.s.archive.fmt_time)
        self.jobs=SourceJobs(self.s,'SHADOW');self.now=int(time.time())
    def test_archived_message_enqueues_reference_and_shadow_never_creates_task(self):
        message(self.s,1,'Купи молоко завтра',now=self.now)
        snap=self.jobs.claim();self.assertIsNotNone(snap)
        before=self.s.db.execute('SELECT count(*) FROM jm_tasks').fetchone()[0]
        self.assertTrue(self.jobs.finish(snap,proposal(),'SHADOW_VALIDATED'))
        self.assertEqual(self.s.db.execute('SELECT count(*) FROM jm_tasks').fetchone()[0],before)
        self.assertNotIn('Купи молоко',repr(self.s.db.execute('SELECT * FROM ji_jobs').fetchall()))
        with self.s.db:self.s.db.execute('DELETE FROM ja_messages')
        self.assertIsNone(self.s.get('ji_shadow',11,snap['source']))
    def test_context_excludes_other_chat_future_and_expired(self):
        message(self.s,1,'молоко вчера',now=self.now-30)
        with self.s.db:self.s.put({'mode':'active','cid':'fixture','since':0,'days':30},'ja_policy',11,33)
        message(self.s,2,'молоко чужое',chat=33,now=self.now-20)
        message(self.s,3,'Купи молоко',now=self.now)
        message(self.s,4,'молоко будущее',now=self.now+60)
        snap=self.jobs.builder.build(3);text=json.dumps(snap['context'],ensure_ascii=False)
        self.assertNotIn('чужое',text);self.assertNotIn('будущее',text);self.assertEqual(snap['context']['messages'][-1]['text'],'Купи молоко')
        self.assertFalse(self.jobs.builder.valid(snap,snap['expires']+1))
    def test_context_excludes_later_same_second_messages_and_later_edits(self):
        message(self.s,1,'Смета октября',now=self.now-30)
        message(self.s,3,'Смета с другой ссылкой',now=self.now-10)
        message(self.s,2,'Уточни смету и смета',now=self.now-10)
        message(self.s,1,'Смета ноября',now=self.now-30,kind='edited_business_message',edit_date=self.now)
        current = self.s.db.execute('SELECT latest FROM ja_messages WHERE id=3').fetchone()[0]
        snap=self.jobs.builder.build(current,self.now)
        self.assertEqual([row['text'] for row in snap['context']['messages']],['Уточни смету и смета'])
    def test_explicit_reply_wins_over_many_shared_words(self):
        common=" ".join(f"термин{n}" for n in range(40))
        message(self.s,1,'Проверь таймер',now=self.now-30)
        for mid in (2,3,4):message(self.s,mid,common,now=self.now-10+mid)
        message(self.s,5,common,now=self.now,reply_to_message={'message_id':1})
        snap=ContextBuilder(self.s,max_messages=3).build(5,self.now)
        refs=snap['context']['messages']
        parent=next(row for row in refs if row['ref']==refs[-1]['reply_to'])
        self.assertEqual(parent['text'],'Проверь таймер')
    def test_edit_revoke_and_delete_invalidate_inflight_result(self):
        for operation in ('edit','revoke','delete'):
            with self.subTest(operation=operation):
                message(self.s,1,'Купи молоко',now=self.now)
                snap=self.jobs.builder.build(self.s.db.execute('SELECT max(id) FROM ja_versions').fetchone()[0])
                with self.s.db:
                    if operation=='edit':message(self.s,1,'Не покупай',now=self.now+1,kind='edited_business_message')
                    elif operation=='revoke':self.s.put({'mode':'off'},'ja_policy',11,22)
                    else:self.s.db.execute('DELETE FROM ja_messages')
                self.assertFalse(self.jobs.finish(snap,proposal(),'test'))
                with self.s.db:
                    self.s.put({'mode':'active','cid':'fixture','since':0,'days':30},'ja_policy',11,22);self.s.db.execute('DELETE FROM ja_messages')
    def test_bounded_queue_and_baseline_do_not_enqueue(self):
        for n in range(1,30):message(self.s,n,'Купи молоко',now=self.now)
        self.assertEqual(self.jobs.stats()['count'],16)
        with self.s.db:self.s.db.execute('DELETE FROM ji_jobs')
        SourceJobs(self.s,'BASELINE');message(self.s,40,'Купи молоко',now=self.now)
        self.assertEqual(self.jobs.stats()['count'],0)
    def test_transcript_arrival_is_independent_event(self):
        value=message(self.s,1,None,now=self.now,voice={'file_id':'synthetic','file_unique_id':'synthetic','duration':1})
        with self.s.db:
            self.s.db.execute('DELETE FROM ji_jobs')
            self.assertTrue(self.s.search.index.record_transcript(11,value,'Купи молоко',{},self.now))
        self.assertEqual(self.jobs.stats()['count'],1)
        self.assertEqual(self.jobs.claim()['context']['messages'][-1]['text'],'Купи молоко')
    def test_explicit_reply_outside_recent_thirty_is_still_authorized(self):
        message(self.s,1,'Купи молоко',now=self.now-7200)
        for mid in range(2,38):message(self.s,mid,'Другая тема '+str(mid),now=self.now-100+mid)
        message(self.s,100,'Только после двух',now=self.now,reply_to_message={'message_id':1})
        version=self.s.db.execute('SELECT max(id) FROM ja_versions').fetchone()[0]
        snap=self.jobs.builder.build(version);last=snap['context']['messages'][-1]
        self.assertIn('reply_to',last)
        parent=next(v for v in snap['context']['messages'] if v['ref']==last['reply_to'])
        self.assertEqual(parent['text'],'Купи молоко')
    def test_deleting_or_editing_context_neighbor_removes_derived_shadow_and_feedback(self):
        from intelligence_adapters import AdaptiveContextLearningAdapter
        for operation in ('delete','edit'):
            message(self.s,1,'Купи молоко завтра',now=self.now-10)
            message(self.s,2,'Только после двух',now=self.now,reply_to_message={'message_id':1})
            version=self.s.db.execute('SELECT max(id) FROM ja_versions').fetchone()[0]
            snap=self.jobs.builder.build(version)
            self.assertTrue(self.jobs.finish(snap,proposal(),'test'))
            self.assertTrue(AdaptiveContextLearningAdapter(self.s).record(snap,'HELPFUL'))
            with self.s.db:
                if operation=='delete':
                    neighbor=next(v for v,d in snap['references'].values() if v!=version)
                    self.s.db.execute('DELETE FROM ja_versions WHERE id=?',(neighbor,))
                else:message(self.s,1,'Отмена',now=self.now+1,kind='edited_business_message')
            self.assertIsNone(self.s.get('ji_shadow',11,version));self.assertIsNone(self.s.get('ji_feedback',11,version))
            with self.s.db:self.s.db.execute('DELETE FROM ja_messages')


class ProviderTest(unittest.IsolatedAsyncioTestCase):
    async def test_strict_output_and_local_address(self):
        calls=[]
        async def handler(request):
            calls.append(request);return httpx.Response(200,json={'choices':[{'message':{'content':json.dumps(proposal())}}]})
        provider=LocalProvider({'id':'test'},transport=httpx.MockTransport(handler));self.addAsyncCleanup(provider.close)
        self.assertEqual(await provider.infer(context(),time.time()+2),proposal());self.assertEqual(calls[0].url.host,'localhost')
    async def test_bad_json_and_large_response_fall_back(self):
        for content in ('not-json','x'*70000):
            provider=LocalProvider({'id':'test'},transport=httpx.MockTransport(lambda _:httpx.Response(200,content=content)))
            try:
                with self.assertRaises(ValueError):await provider.infer(context(),time.time()+2)
            finally:await provider.close()
    async def test_deadline_and_remote_socket_rejected(self):
        with self.assertRaises(ValueError):LocalProvider({'id':'test'},'http://external')
        provider=LocalProvider({'id':'test'},transport=httpx.MockTransport(lambda _:httpx.Response(200)))
        try:
            with self.assertRaises(ValueError):await provider.infer(context(),time.time()-1)
        finally:await provider.close()
    async def test_three_failures_open_circuit_without_task_mutation(self):
        jobs=SimpleNamespace(claim=lambda:dict(context=context(),expires=time.time()+30),finish=lambda *args:True)
        class R:
            async def profile_work(self,owner,fn):return fn(SimpleNamespace(store=SimpleNamespace(intelligence=jobs)))
        with patch.dict('os.environ',{'JOURNAL_INTELLIGENCE_MODE':'BASELINE'}):runtime=IntelligenceRuntime(R())
        class Broken:
            async def infer(self,*args):raise TimeoutError()
        runtime.provider=Broken()
        with patch('intelligence_router.route',return_value=('LLM_REQUIRED',None)):
            for _ in range(3):await runtime.process(11)
        self.assertEqual(runtime.snapshot()['circuit'],'OPEN');self.assertFalse(runtime.snapshot()['automatic_task_mutation'])
    async def test_active_mode_is_not_silently_enabled(self):
        with patch.dict('os.environ',{'JOURNAL_INTELLIGENCE_MODE':'CONTEXT_ACTIVE'}):runtime=IntelligenceRuntime(None)
        self.assertEqual(runtime.mode,'BASELINE');self.assertIsNone(runtime.provider)
