"""P0 V3: реальные SQLite/state machine, без private production data."""
import asyncio,time,unittest
from unittest.mock import patch
from qa import test_concurrency as c
from ingress_recovery import classify

class RecoveryTest(unittest.IsolatedAsyncioTestCase):
    asyncSetUp=c.ConcurrentTest.asyncSetUp
    asyncTearDown=c.ConcurrentTest.asyncTearDown
    key_for=c.ConcurrentTest.key_for
    register=c.ConcurrentTest.register
    submit=c.ConcurrentTest.submit
    until=c.ConcurrentTest.until
    processed=c.ConcurrentTest.processed

    async def test_legacy_terminal_missing_metadata_recovery_preserves_cursor_ttl_and_accounts(self):
        for owner in (11,22,33,44,55):await self.register(owner)
        start=self.ident+1;updates=[]
        for number in range(184):
            self.ident+=1;updates.append(c.event(self.ident,11,1000+number,text='Синтетический источник'))
        original=self.api.call;calls=0
        async def api(method,**params):
            nonlocal calls
            if method=='getBusinessConnection' and params.get('business_connection_id')=='11':calls+=1;raise c.bot.ApiError(403)
            return await original(method,**params)
        self.api.call=api
        self.assertTrue(self.runtime.ingest(updates,observed=time.time()-4*3600))
        with self.runtime.db:
            self.runtime.db.execute("UPDATE jr_ingress SET state='TERMINAL',reason='EXTERNAL_API_UNAVAILABLE' WHERE id=?",(start,))
            self.runtime.db.execute('UPDATE jr_inbox SET attempts=2 WHERE id=?',(start,))
            self.runtime.db.execute('DELETE FROM jr_ingress WHERE id IN (?,?)',(self.ident-1,self.ident))
        cursor=self.runtime.central.get('cursor');expiry=dict(self.runtime.db.execute('SELECT id,expires FROM jr_inbox'))
        await self.until(lambda:self.runtime.db.execute('SELECT count(*) FROM jr_inbox').fetchone()[0]==0,20)
        self.assertEqual(calls,184)
        self.assertEqual(self.runtime.central.get('cursor'),cursor)
        outcomes=self.runtime.db.execute('SELECT id,outcome,reason,expires FROM jr_ingress_outcomes WHERE id>=?',(start,)).fetchall()
        self.assertEqual(len(outcomes),184)
        self.assertTrue(all(o=='REJECTED' and reason=='CONNECTION_UNAVAILABLE' and expires==expiry[ident] for ident,o,reason,expires in outcomes))
        self.assertEqual(self.runtime.db.execute('SELECT count(*) FROM journal_accounts').fetchone()[0],5)
        self.assertEqual(self.runtime.db.execute('PRAGMA integrity_check').fetchone(),('ok',))
        self.assertEqual(self.runtime.health()['recovery']['remaining'],0)

    async def test_route_rejection_does_not_skip_fresh_access_check_for_dependent_message(self):
        await self.register(11);original=self.api.call;calls=0
        async def api(method,**params):
            nonlocal calls
            if method=='getBusinessConnection':
                calls+=1
                if calls==1:raise c.bot.ApiError(400)
            return await original(method,**params)
        self.api.call=api
        for n in range(2):self.ident+=1;self.submit(c.event(self.ident,11,700+n,text='Синтетическое событие'))
        await self.processed();self.assertGreaterEqual(calls,2)
        self.assertEqual(self.runtime.db.execute("SELECT count(*) FROM jr_ingress_outcomes WHERE outcome='REJECTED'").fetchone()[0],1)

    async def test_unknown_partial_admin_stays_fenced_without_blocking_independent_profile(self):
        await self.register(11);await self.register(33)
        self.ident+=1;ident=self.ident;self.submit(c.direct(ident,11,'/broadcast'))
        with self.runtime.db:
            self.runtime.db.execute("UPDATE jr_ingress SET state='UNKNOWN',reason='RECONCILIATION_REQUIRED' WHERE id=?",(ident,))
            self.runtime.db.execute('INSERT INTO jr_admin_effects VALUES (?,?,?)',(ident,'synthetic',time.time()+30))
        self.ident+=1;self.submit(c.direct(self.ident,33,'/version'))
        await self.until(lambda:self.runtime.db.execute('SELECT 1 FROM jr_inbox WHERE id=?',(self.ident,)).fetchone() is None)
        self.assertEqual(self.runtime.db.execute('SELECT state FROM jr_ingress WHERE id=?',(ident,)).fetchone()[0],'UNKNOWN')

    def test_contextual_classification_matrix(self):
        for code in (400,403,404):self.assertEqual(classify('getBusinessConnection',code)[1],'reject_route')
        for code in (429,500,503):self.assertEqual(classify('getBusinessConnection',code)[1],'retry')
        self.assertEqual(classify('answerCallbackQuery',400)[0],'CALLBACK_EXPIRED')
        self.assertEqual(classify('getUpdates',409)[0],'POLLING_CONFLICT')
        self.assertEqual(classify('sendMessage',503,'timeout')[0],'DELIVERY_UNKNOWN')
        self.assertEqual(classify('getBusinessConnection',401)[1],'fatal')

    async def test_resolved_technical_metadata_has_enforced_expiry(self):
        await self.register(11);self.ident+=1;ident=self.ident
        self.submit(c.direct(ident,11,'/version'));await self.processed()
        with self.runtime.db:self.runtime.db.execute('UPDATE jr_ingress_outcomes SET expires=? WHERE id=?',(time.time()-1,ident))
        await self.runtime.recovery.reconcile()
        self.assertIsNone(self.runtime.db.execute('SELECT 1 FROM jr_ingress_outcomes WHERE id=?',(ident,)).fetchone())
