"""Incident regressions: настоящие SQLite/locks/threads, только синтетический API."""
import asyncio
import threading
import time
import unittest
from unittest.mock import patch
from qa import test_concurrency as con
from runtime_safety import LockContractError,WorkTimeout,admin_event,ingress_deadline


class IncidentTest(unittest.IsolatedAsyncioTestCase):
    asyncSetUp=con.ConcurrentTest.asyncSetUp
    asyncTearDown=con.ConcurrentTest.asyncTearDown
    key_for=con.ConcurrentTest.key_for
    submit=con.ConcurrentTest.submit
    until=con.ConcurrentTest.until
    processed=con.ConcurrentTest.processed
    register=con.ConcurrentTest.register
    consent=con.ConcurrentTest.consent

    async def open_audience(self,owner):
        from journal_screen import delivered
        def show(a):
            with a.store.db:
                delivered(a.store,owner,99,dict(section='broadcast',history=['start']),
                          {'reply_markup':{'inline_keyboard':[[{'callback_data':f'jbm:{owner}:refresh:0'}]]}},
                          {'chat':{'id':owner},'message_id':42})
        await self.runtime.profile_work(owner,show)

    def refresh(self,owner):
        self.ident+=1
        return {'update_id':self.ident,'callback_query':{'id':'synthetic-'+str(self.ident),'from':{'id':owner},
            'data':f'jbm:{owner}:refresh:0','message':{'message_id':42,'chat':{'id':owner,'type':'private'},'from':{'id':99,'is_bot':True}}}}

    async def test_admin_self_and_two_admin_refresh_complete_without_nested_lock(self):
        await self.consent(11);await self.consent(33);self.runtime.broadcast.admins=frozenset((11,33))
        await self.open_audience(11);await self.open_audience(33)
        start=time.monotonic();self.submit(self.refresh(11));self.submit(self.refresh(33))
        await self.processed()
        self.assertLess(time.monotonic()-start,2)
        self.assertFalse(self.runtime.handling_owners)
        # Фоновая короткая транзакция может начаться сразу после drain.
        await self.until(lambda:not any(lock.locked() for lock in self.runtime.owner_locks.values()))
        self.assertEqual(self.runtime.metrics.counts['handler_timeouts'],0)

    async def test_lock_reentry_is_rejected_instead_of_waiting_forever(self):
        lock=self.runtime.owner_locks[11]
        async with lock:
            with self.assertRaisesRegex(LockContractError,'LOCK_REENTRY'):
                async with lock:pass
        self.assertFalse(lock.locked())

    async def test_cancelled_executor_job_cannot_overlap_retry_or_block_other_owner(self):
        await self.register(11);await self.register(33)
        entered=threading.Event();release=threading.Event();writes=[]
        def operation(account):
            entered.set();release.wait(8)
            with account.store.db:account.store.put('committed','incident_fixture')
            writes.append(1)
        running=asyncio.create_task(self.runtime.work(11,operation))
        try:
            await self.until(entered.is_set);running.cancel()
            with self.assertRaises(asyncio.CancelledError):await running
            self.runtime.config.work_timeout=.15
            with self.assertRaises(WorkTimeout):await self.runtime.work(11,lambda a:writes.append(2))
            self.assertEqual(writes,[])
            before=len(self.api.sent);self.ident+=1;self.submit(con.direct(self.ident,33,'/version'))
            await self.until(lambda:any(v[2].get('chat_id')==33 for v in self.api.sent[before:]))
        finally:
            release.set();self.runtime.config.work_timeout=15
            await self.until(lambda:not self.runtime.pending_work)
        self.assertEqual(writes,[1])
        self.assertEqual(await self.runtime.work(11,lambda a:a.store.get('incident_fixture')),'committed')

    async def test_nested_runtime_work_from_executor_fails_fast(self):
        await self.register(11)
        def nested(account):return asyncio.run(self.runtime.work(11,lambda a:1))
        with self.assertRaisesRegex(LockContractError,'NESTED_PROFILE_WORK'):await self.runtime.work(11,nested)
        with self.assertRaisesRegex(LockContractError,'ASYNC_PROFILE_OPERATION'):
            await self.runtime.work(11,lambda a:self.runtime.work(11,lambda b:1))

    async def test_hung_audience_http_times_out_and_other_profile_keeps_progress(self):
        await self.consent(11);await self.register(33);self.runtime.broadcast.admins=frozenset((11,))
        await self.open_audience(11)
        original=self.api.call;entered=asyncio.Event();gate=asyncio.Event()
        async def api(method,**params):
            if method=='getBusinessConnection' and params.get('business_connection_id')=='11':
                entered.set();await gate.wait()
            return await original(method,**params)
        self.api.call=api;self.runtime.config.handler_timeout=.2
        try:
            update=self.refresh(11);self.submit(update);await asyncio.wait_for(entered.wait(),2)
            self.ident+=1;self.submit(con.direct(self.ident,33,'/version'))
            await self.until(lambda:self.runtime.metrics.counts['handler_timeouts']>=1)
            state=self.runtime.db.execute('SELECT state,reason FROM jr_ingress WHERE id=?',(update['update_id'],)).fetchone()
            self.assertEqual(state,('RETRY','HANDLER_TIMEOUT'))
            self.assertIsNotNone(self.runtime.db.execute('SELECT 1 FROM jr_inbox WHERE id=?',(update['update_id'],)).fetchone())
            self.assertFalse(self.runtime.owner_locks[11].locked())
        finally:gate.set();self.runtime.config.handler_timeout=30;self.api.call=original

    async def test_admin_partial_replay_deduplicates_campaign_and_outbox(self):
        await self.consent(11);self.runtime.broadcast.admins=frozenset((11,))
        message={'message':{'chat':{'id':11,'type':'private'},'from':{'id':11},'text':'/announce_update'}}
        for _ in range(2):
            token=admin_event.set({'id':9999,'expires':time.time()+100,'reply':0})
            try:self.assertTrue(await self.runtime.broadcast.handle(message))
            finally:admin_event.reset(token)
        self.assertEqual(self.runtime.db.execute('SELECT count(*) FROM jb_campaigns').fetchone()[0],1)
        self.assertEqual(self.runtime.db.execute('SELECT count(*) FROM jr_admin_effects').fetchone()[0],1)
        count=await self.runtime.work(11,lambda a:a.store.db.execute('SELECT count(*) FROM state WHERE k IN (?,?)',
            (a.store.index(('jr_admin_reply',9999,0)),a.store.index(('jr_admin_reply',9999,1)))).fetchone()[0])
        # Карточка и управление теперь отправляются одним заданием.
        self.assertEqual(count,1)
        self.assertTrue(await self.runtime.work(11,lambda a:a.store.get("jr_admin_reply",9999,0)))
        self.assertIsNone(await self.runtime.work(11,lambda a:a.store.get("jr_admin_reply",9999,1)))

    async def test_terminal_event_preserves_lane_head_and_does_not_stop_other_owner(self):
        await self.register(11);await self.register(33)
        original=self.runtime.apply
        # The fixture predicate avoids exposing or inspecting any actual payload.
        def operation(account,update,*args):
            if account.store.get('owner')==11:raise ValueError('synthetic')
            return original(account,update,*args)
        with patch.object(self.runtime,'apply',new=operation):
            self.ident+=1;ident=self.ident;self.submit(con.direct(ident,11,'/settings'))
            for attempt in (1,2,3):
                await self.until(lambda:self.runtime.db.execute('SELECT attempts FROM jr_inbox WHERE id=?',(ident,)).fetchone()[0]>=attempt)
                with self.runtime.db:self.runtime.db.execute('UPDATE jr_inbox SET due=0 WHERE id=?',(ident,))
            state=self.runtime.db.execute('SELECT state FROM jr_ingress WHERE id=?',(ident,)).fetchone()[0]
            self.assertEqual(state,'TERMINAL')
            before=len(self.api.sent);self.ident+=1;self.submit(con.direct(self.ident,33,'/settings'))
            await self.until(lambda:any(v[2].get('chat_id')==33 for v in self.api.sent[before:]))
            self.assertIn('INGRESS_TERMINAL',self.runtime.health()['reasons'])

    async def test_timeout_delivery_is_durable_unknown_without_automatic_repeat(self):
        await self.register(11)
        for _ in range(1000):
            queued=await self.runtime.work(11,lambda a:a.store.db.execute('SELECT count(*) FROM queue').fetchone()[0])
            if not queued and 11 not in self.runtime.sending:break
            await asyncio.sleep(.01)
        self.assertEqual(queued,0)
        await self.until(lambda:11 not in self.runtime.sending)
        self.api.errors[11]=con.bot.ApiError(503,category='timeout')
        self.ident+=1;self.submit(con.direct(self.ident,11,'/settings'))
        for _ in range(300):
            unknown=await self.runtime.work(11,lambda a:a.store.db.execute("SELECT count(*) FROM jr_sends WHERE state='UNKNOWN'").fetchone()[0])
            if unknown:break
            await asyncio.sleep(.01)
        self.assertEqual(unknown,1)
        before=len(self.api.sent);await asyncio.sleep(1.2)
        self.assertEqual(len(self.api.sent),before)
        self.assertEqual(await self.runtime.work(11,lambda a:a.store.db.execute('SELECT count(*) FROM queue').fetchone()[0]),1)

    async def test_expired_ingress_cannot_start_queued_profile_mutation(self):
        await self.register(11)
        token=ingress_deadline.set(time.time()-1);writes=[]
        try:
            with self.assertRaisesRegex(WorkTimeout,'INGRESS_RETENTION_EXCEEDED'):
                await self.runtime.work(11,lambda a:writes.append(1))
        finally:ingress_deadline.reset(token)
        self.assertEqual(writes,[])

    async def test_search_compute_uses_readonly_export_outside_ingress_transaction(self):
        await self.consent(11);observed=[]
        class Provider:
            def __init__(inner,index):
                self.assertTrue(threading.current_thread().name.startswith('journal-export'))
                self.assertFalse(index.db.in_transaction)
                self.assertEqual(index.db.execute('PRAGMA query_only').fetchone()[0],1)
                inner.status={'state':'READY'};observed.append(1)
            def search(inner,query):return []
        with patch('deep_search.HybridSearchProvider',new=Provider):
            self.ident+=1;self.submit(con.direct(self.ident,11,'/search --semantic синтетический запрос'))
            await self.processed()
        self.assertEqual(observed,[1])
        self.assertEqual(self.runtime.metrics.counts['handler_errors'],0)

    async def test_readonly_search_requests_conditional_repair_on_profile_writer(self):
        await self.consent(11)
        with patch.object(self.runtime.search,'schedule_many'):
            if self.runtime.search.active:await self.runtime.search.active
            self.ident+=1;self.submit(con.event(self.ident,11,990,text='Синтетический источник'))
            await self.processed()
            def corrupt(account):
                st=account.store;v=st.db.execute('SELECT max(id) FROM ja_versions').fetchone()[0]
                source=st.search.index.read_source(v)
                with st.db:st.db.execute('INSERT OR REPLACE INTO js_documents VALUES (?,?,?,?,?,?)',(v,bytes.fromhex(source['scope']),st.search.index.model_id,source['digest'],b'corrupt',time.time()+60))
                return v
            version=await self.runtime.work(11,corrupt)
            class Provider:
                def __init__(inner,index):index.query_corrupt=[version];inner.status={'state':'READY'}
                def search(inner,query):return []
            with patch('deep_search.HybridSearchProvider',new=Provider):
                self.ident+=1;self.submit(con.direct(self.ident,11,'/search --semantic источник'))
                await self.processed()
            result=await self.runtime.work(11,lambda a:(a.store.db.execute('SELECT count(*) FROM js_documents WHERE version=?',(version,)).fetchone()[0],a.store.db.execute('SELECT count(*) FROM js_jobs WHERE version=?',(version,)).fetchone()[0]))
            self.assertEqual(result,(0,1))
