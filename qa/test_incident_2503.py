"""V4: воспроизведение инцидента, изоляция и сохранность, без production data."""
import asyncio
import json
import time
import unittest
from unittest.mock import patch
from qa import test_concurrency as c
from ops.recovery_gate_2503 import qualifies
from pathlib import Path
import sqlite3
import tempfile
from cryptography.fernet import Fernet
from journal_runtime import Runtime


class IncidentV4(unittest.IsolatedAsyncioTestCase):
    asyncSetUp=c.ConcurrentTest.asyncSetUp
    asyncTearDown=c.ConcurrentTest.asyncTearDown
    key_for=c.ConcurrentTest.key_for
    register=c.ConcurrentTest.register
    submit=c.ConcurrentTest.submit
    until=c.ConcurrentTest.until
    processed=c.ConcurrentTest.processed

    def legacy(self,update,state='TERMINAL',reason='EXTERNAL_API_UNAVAILABLE'):
        self.submit(update)
        with self.runtime.db:
            self.runtime.db.execute('UPDATE jr_inbox SET received=?,expires=?,attempts=2 WHERE id=?',(time.time()-14400,time.time()+1000,update['update_id']))
            self.runtime.db.execute('UPDATE jr_ingress SET state=?,reason=? WHERE id=?',(state,reason,update['update_id']))
        return self.runtime.db.execute('SELECT expires FROM jr_inbox WHERE id=?',(update['update_id'],)).fetchone()[0]

    async def test_exact_incident_318_305_13_plus_new_same_lane(self):
        for owner in (11,22,33,44,55):await self.register(owner)
        updates=[c.event(1000+n,(11,22,33,44,55)[n%5],1000+n,text='Синтетический журнал') for n in range(305)]
        self.assertTrue(self.runtime.ingest(updates,observed=time.time()-14400))
        await self.until(lambda:self.runtime.db.execute('SELECT count(*) FROM jr_inbox').fetchone()[0]==0,30)
        old=c.direct(1305,11,'/version');self.legacy(old)
        tail=[c.direct(1306+n,11,'/settings') for n in range(12)]
        self.assertTrue(self.runtime.ingest(tail,observed=time.time()-14400))
        self.assertTrue(self.runtime.ingest([c.direct(1318,11,'/settings')]))
        # Исторических remaining=13; total inbox=14. В исходном описании это разные счётчики.
        self.assertEqual(self.runtime.db.execute('SELECT count(*) FROM jr_inbox').fetchone()[0],14)
        cursor=self.runtime.central.get('cursor');expiry=dict(self.runtime.db.execute('SELECT id,expires FROM jr_inbox'))
        await self.processed()
        self.assertEqual(self.runtime.central.get('cursor'),cursor)
        for ident,expires in expiry.items():
            self.assertEqual(self.runtime.db.execute('SELECT expires FROM jr_ingress_outcomes WHERE id=?',(ident,)).fetchone()[0],expires)
        self.assertEqual(self.runtime.db.execute('PRAGMA integrity_check').fetchone(),('ok',))
        self.assertEqual(self.runtime.db.execute('SELECT count(*) FROM journal_accounts').fetchone()[0],5)

    async def test_control_bypasses_blocked_owner_actor_and_lane(self):
        await self.register(11);await self.register(33)
        self.legacy(c.direct(1000,11,'/broadcast'))
        started=time.monotonic();before=len(self.api.sent)
        for n,name in enumerate(('/version','/runtime_status','/help')):self.submit(c.direct(1001+n,11,name))
        await self.until(lambda:self.runtime.db.execute("SELECT count(*) FROM jr_control WHERE state='SENT'").fetchone()[0]==3,3)
        self.assertLess(time.monotonic()-started,3)
        self.assertEqual(self.runtime.db.execute('SELECT state FROM jr_ingress WHERE id=1000').fetchone()[0],'TERMINAL')
        self.assertEqual(self.runtime.db.execute("SELECT count(*) FROM jr_control WHERE state='SENT'").fetchone()[0],3)

    async def test_unknown_control_delivery_is_not_repeated(self):
        await self.register(11)
        await self.until(lambda:any(p.get('chat_id')==11 for _,_,p in self.api.sent))
        self.api.errors[11]=c.bot.ApiError(503,category='timeout')
        self.submit(c.direct(1000,11,'/version'))
        await self.until(lambda:self.runtime.db.execute("SELECT 1 FROM jr_control WHERE id=1000 AND state='UNKNOWN'").fetchone())
        before=len(self.api.sent);await asyncio.sleep(1.1)
        self.assertEqual(len(self.api.sent),before)
        self.assertIn('OUTBOX_UNKNOWN_DELIVERY',self.runtime.health()['reasons'])

    async def test_private_safe_recovery_and_profile_marker_deduplicate(self):
        await self.register(11)
        update=c.direct(1000,11,'/settings');expiry=self.legacy(update,'UNKNOWN')
        await self.runtime.work(11,self.runtime.apply,update,time.time(),None)
        await self.runtime.recovery.reconcile();await self.processed()
        self.assertEqual(self.runtime.db.execute('SELECT reason,expires FROM jr_ingress_outcomes WHERE id=1000').fetchone(),('ACCOUNT_COMMIT_CONFIRMED',expiry))

    async def test_business_variants_and_metadata_repair(self):
        await self.register(11)
        for n,kind in enumerate(('business_message','edited_business_message','deleted_business_messages','business_connection')):
            ident=1000+n
            update=c.event(ident,11,1000+n,kind,text='Синтетическое событие') if kind!='business_connection' else {'update_id':ident,'business_connection':{'id':'11','user':{'id':11},'is_enabled':True}}
            self.legacy(update,'PROCESSING' if n%2 else 'UNKNOWN')
        await self.runtime.recovery.reconcile();await self.processed()
        self.submit(c.direct(1100,11,'/settings'))
        with self.runtime.db:self.runtime.db.execute('DELETE FROM jr_ingress WHERE id=1100')
        await self.runtime.recovery.reconcile();await self.processed()
        self.assertEqual(self.runtime.metrics.counts['handler_errors'],0)

    async def test_legacy_rejected_route_keeps_expected_owner_and_forces_dependent_get(self):
        await self.register(11)
        key=self.runtime.central.index(('business_route','11'))
        with self.runtime.db:self.runtime.db.execute('INSERT INTO journal_connections VALUES (?,?)',(key,11))
        calls=[];original=self.api.call
        async def api(method,**params):
            if method=='getBusinessConnection':calls.append(1);raise c.bot.ApiError(403)
            return await original(method,**params)
        self.api.call=api
        self.legacy(c.event(1000,11,1000,text='Синтетическое событие'))
        self.submit(c.event(1001,11,1001,text='Синтетическое зависимое событие'))
        await self.processed()
        self.assertEqual(len(calls),2)
        self.assertEqual(self.runtime.db.execute('SELECT user_id FROM journal_connections WHERE connection=?',(key,)).fetchone(),(11,))
        self.assertEqual(self.runtime.db.execute("SELECT count(*) FROM jr_ingress_outcomes WHERE id>=1000 AND outcome='REJECTED'").fetchone()[0],2)

    async def test_unknown_admin_and_unreadable_metadata_are_not_blanket_reset(self):
        await self.register(11)
        self.legacy(c.direct(1000,11,'/broadcast'),'UNKNOWN')
        self.legacy({'update_id':1001,'unsupported':True},'UNKNOWN',None)
        await self.runtime.recovery.reconcile()
        await self.until(lambda:self.runtime.db.execute("SELECT count(*) FROM jr_recovery_v4 WHERE decision='FENCED'").fetchone()[0]==2)
        self.assertEqual(self.runtime.db.execute("SELECT count(*) FROM jr_recovery_v4 WHERE decision='FENCED'").fetchone()[0],2)
        self.assertEqual(self.runtime.db.execute('SELECT count(*) FROM jr_inbox').fetchone()[0],2)
        trace=json.dumps(self.runtime.db.execute('SELECT event_type,stage,method,code,category,attempts,state,decision,reason FROM jr_ingress_trace').fetchall())
        self.assertNotIn('/broadcast',trace);self.assertNotIn('chat_id',trace)

    async def test_isolated_health_keeps_diagnostics_and_requires_real_proofs(self):
        await self.register(11);await self.register(33)
        self.legacy(c.direct(1000,11,'/broadcast'),'UNKNOWN')
        self.submit(c.direct(1001,33,'/settings'))
        await self.until(lambda:self.runtime.db.execute('SELECT 1 FROM jr_inbox WHERE id=1001').fetchone() is None)
        await self.runtime.recovery.canary();self.runtime.control.tick()
        self.runtime.last_poll=time.time();self.runtime.last_ingress_progress=time.time()-20
        h=self.runtime.health()
        self.assertTrue(h['recovery']['isolated']);self.assertEqual(h['state'],'DEGRADED')
        self.assertTrue(h['safe_operational']);self.assertIn('INGRESS_STALLED',h['reasons']);self.assertTrue(qualifies(h,time.time()))
        self.runtime.recovery.pipeline_at=0
        self.assertFalse(self.runtime.health()['safe_operational'])

    async def test_expiry_does_not_extend_technical_trace(self):
        await self.register(11);self.legacy(c.direct(1000,11,'/broadcast'),'UNKNOWN')
        await self.runtime.recovery.reconcile()
        with self.runtime.db:
            for table in ('jr_recovery_v4','jr_ingress_trace'):self.runtime.db.execute('UPDATE '+table+' SET expires=?',(time.time()-1,))
            self.runtime.db.execute('DELETE FROM jr_inbox WHERE id=1000')
        await self.runtime.recovery.reconcile()
        for table in ('jr_recovery_v4','jr_ingress_trace'):self.assertEqual(self.runtime.db.execute('SELECT count(*) FROM '+table).fetchone()[0],0)

    async def test_control_auth_and_foreign_chat_rejected(self):
        update=c.direct(1000,11,'/version');update['message']['chat']['id']=33
        self.submit(update);await self.processed()
        self.assertFalse(self.runtime.db.execute('SELECT 1 FROM jr_control').fetchone())

    async def test_legacy_readonly_admin_callback_is_superseded(self):
        await self.register(11)
        update={'update_id':1000,'callback_query':{'id':'synthetic','from':{'id':11},'data':'jbm:11:refresh:0','message':{'message_id':1,'chat':{'id':11,'type':'private'},'from':{'id':99,'is_bot':True}}}}
        self.legacy(update,'UNKNOWN');await self.runtime.recovery.reconcile()
        await self.until(lambda:self.runtime.db.execute('SELECT 1 FROM jr_ingress_outcomes WHERE id=1000').fetchone())
        self.assertEqual(self.runtime.db.execute('SELECT outcome,reason FROM jr_ingress_outcomes WHERE id=1000').fetchone(),('REJECTED','LEGACY_READ_QUERY_SUPERSEDED'))


class GateTest(unittest.TestCase):
    def test_no_freshness_or_probe_bypass(self):
        now=time.time();h={'health_version':4,'at':now,'heartbeat':now,'scheduler_liveness':True,'healthy':True,'safe_operational':True,'state':'HEALTHY','pipeline_probe_at':now,'control_plane':{'probe_at':now},'recovery':{'canary_at':now,'remaining':0}}
        self.assertTrue(qualifies(h,now))
        for name in ('at','heartbeat','pipeline_probe_at'):
            changed={**h,name:now-11};self.assertFalse(qualifies(changed,now))
        self.assertFalse(qualifies({**h,'control_plane':{}},now))
        self.assertFalse(qualifies({**h,'recovery':{'canary_at':now,'remaining':1}},now))


class LegacyCommittedControl(unittest.IsolatedAsyncioTestCase):
    async def test_outbox_without_legacy_send_ledger_stays_unknown_without_resend(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'journal-99.sqlite3';key=Fernet.generate_key();api=c.FakeAPI()
            account=c.bot.open_profile(path,key)
            with account.store.db:
                account.store.put(11,'owner');account.store.say(11,'Синтетический ранее отправленный ответ')
            account.close()
            r=Runtime(c.bot,path,key,99,api)
            task=asyncio.create_task(r.run())
            try:
                await r.work(11,lambda a:None)
                await asyncio.sleep(.2)
                self.assertEqual(await r.work(11,lambda a:a.store.db.execute('SELECT state FROM jr_sends').fetchone()),('UNKNOWN',))
                self.assertFalse(api.sent)
                self.assertEqual(await r.work(11,lambda a:a.store.db.execute('SELECT count(*) FROM queue').fetchone()[0]),1)
            finally:r.stopping.set();await task

    async def test_legacy_pending_with_committed_profile_reply_does_not_create_second_control_reply(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'journal-99.sqlite3';key=Fernet.generate_key();api=c.FakeAPI()
            with sqlite3.connect(path) as db:
                store=c.bot.Store(db,key)
                with db:store.put(11,'owner')
            db.close()
            r=Runtime(c.bot,path,key,99,api)
            update=c.direct(1000,11,'/version');r.ingest([update])
            with r.db:r.db.execute('UPDATE jr_inbox SET control=0 WHERE id=1000')
            await r.work(11,r.apply,update,time.time(),None)
            self.assertEqual(await r.work(11,lambda a:a.store.db.execute('SELECT count(*) FROM queue').fetchone()[0]),1)
            task=asyncio.create_task(r.run())
            try:
                deadline=time.monotonic()+5
                while r.db.execute('SELECT count(*) FROM jr_inbox').fetchone()[0] or not api.sent:
                    self.assertLess(time.monotonic(),deadline);await asyncio.sleep(.01)
                await asyncio.sleep(.15)
                self.assertEqual(len(api.sent),1)
                self.assertFalse(r.db.execute('SELECT 1 FROM jr_control').fetchone())
            finally:r.stopping.set();await task
