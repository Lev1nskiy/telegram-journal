"""Настоящий runtime/outbox, контролируемая Telegram API без внешней отправки."""
import asyncio,os,time,unittest
from datetime import datetime
from zoneinfo import ZoneInfo
from unittest.mock import patch
import tempfile
from pathlib import Path
from cryptography.fernet import Fernet
from journal_runtime import Runtime
from qa import test_concurrency as fixtures
import bot_22_experimental as bot


class DeliveryTest(unittest.IsolatedAsyncioTestCase):
    asyncSetUp=fixtures.ConcurrentTest.asyncSetUp
    asyncTearDown=fixtures.ConcurrentTest.asyncTearDown
    key_for=fixtures.ConcurrentTest.key_for
    submit=fixtures.ConcurrentTest.submit
    until=fixtures.ConcurrentTest.until
    processed=fixtures.ConcurrentTest.processed
    register=fixtures.ConcurrentTest.register

    async def pending(self,owner):return await self.runtime.profile_work(owner,lambda a:a.store.db.execute('SELECT count(*) FROM queue').fetchone()[0])
    async def drain(self,owner):
        until=time.monotonic()+20
        while await self.pending(owner) or owner in self.runtime.sending:
            if time.monotonic()>until:self.fail('Outbox did not drain')
            await asyncio.sleep(.05)

    async def queue_edit(self,owner):
        def create(account):
            with account.store.db:
                search=account.store.search;token,state=search.new(owner)
                account.store.db.execute('DELETE FROM queue');state['message']=100
                search.save(token,state);search.send(token,state)
            return token
        return await self.runtime.profile_work(owner,create)

    async def test_edit_missing_falls_back_once_and_strips_internal_metadata(self):
        await self.register(11);await self.drain(11);self.api.sent.clear()
        self.api.errors[11]=bot.ApiError(400,category='edit_unavailable');token=await self.queue_edit(11);await self.drain(11)
        self.assertEqual(len(self.api.sent),1);self.assertEqual(self.api.sent[0][1],'sendMessage')
        self.assertFalse(any(k.startswith('_') and k!='_upload' for k in self.api.sent[0][2]))
        def again(a):
            with a.store.db:
                state=a.store.search.valid(11,token);state['revision']+=1;a.store.search.send(token,state)
        self.api.errors[11]=bot.ApiError(400,category='edit_unavailable')
        await self.runtime.profile_work(11,again);await self.drain(11);self.assertEqual(len(self.api.sent),1)

    async def test_not_modified_has_no_fallback(self):
        await self.register(11);await self.drain(11);self.api.sent.clear()
        self.api.errors[11]=bot.ApiError(400,category='message_not_modified');await self.queue_edit(11);await self.drain(11)
        self.assertEqual(self.api.sent,[])

    async def test_fallback_unknown_is_not_retried(self):
        await self.register(11);await self.drain(11);original=self.api.call;calls=[]
        async def call(method,**params):
            if params.get('chat_id')==11:
                calls.append(method)
                raise bot.ApiError(400,category='edit_unavailable') if method=='editMessageText' else bot.ApiError(503,category='timeout')
            return await original(method,**params)
        self.api.call=call;await self.queue_edit(11)
        await self.until(lambda:len(calls)>=2);await asyncio.sleep(1.5)
        self.assertEqual(calls,['editMessageText','sendMessage'])
        state=await self.runtime.profile_work(11,lambda a:a.store.db.execute('SELECT state FROM jr_sends').fetchall())
        self.assertIn(('UNKNOWN',),state)

    async def test_MB19_fifty_profiles_briefing_burst_preserves_ingress(self):
        with patch.dict(os.environ,{'JOURNAL_MORNING_BRIEFING':'0'}):
            for owner in range(101,151):
                self.ident+=1;self.submit(fixtures.direct(self.ident,owner,'/start'))
            # Это холодное создание50 SQLite-профилей, не control latency.
            await self.runtime.wait_ingress_idle(timeout=120)
            for owner in range(101,151):await self.drain(owner)
            self.api.sent.clear()
            stamp=datetime.now(ZoneInfo('Europe/Moscow')).strftime('%H:%M')
            for owner in range(101,151):
                await self.runtime.profile_work(owner,lambda a:a.store.briefing.update(a.store.get('owner'),time=stamp,late_minutes=60))
        with patch.dict(os.environ,{'JOURNAL_MORNING_BRIEFING':'1'}):
            for owner in range(101,151):await self.runtime.profile_work(owner,lambda a:a.store.briefing.schedule(a.store.get('owner')))
            self.ident+=1;start=time.monotonic();self.submit(fixtures.direct(self.ident,101,'/version'));await self.processed()
            # 50 cold SQLite profiles + outbox burst is not a control-latency check;
            # hosted runners can be ~2x slower, so use a deadlock guard with headroom.
            budget=60
            await self.until(lambda:len([s for s in self.api.sent if 'Доброе утро' in s[2].get('text','')])==50,timeout=budget)
            self.assertLess(time.monotonic()-start,budget)
            for owner in range(101,151):
                receipts=await self.runtime.profile_work(owner,lambda a:a.store.db.execute('SELECT state FROM jmb_daily').fetchall())
                self.assertEqual(receipts,[('SENT',)])


class PrimaryBriefingTest(unittest.IsolatedAsyncioTestCase):
    async def test_primary_search_receipt_commits_before_return_to_central_loop(self):
        class API(fixtures.FakeAPI):
            async def call(self,method,**params):
                result=await super().call(method,**params)
                return {'message_id':100} if method=='sendMessage' else result
        with tempfile.TemporaryDirectory() as temporary,patch.dict(os.environ,{'JOURNAL_MORNING_BRIEFING':'0'}):
            path=Path(temporary)/'journal-99.sqlite3';key=Fernet.generate_key();account=bot.open_profile(path,key)
            with account.store.db:account.store.put(11,'owner')
            account.close();api=API();r=Runtime(bot,path,key,99,api);running=asyncio.create_task(r.run())
            try:
                r.ingest([fixtures.direct(101,11,'/search')]);deadline=time.monotonic()+10
                while not any('Deep Search' in s[2].get('text','') for s in api.sent):
                    if running.done():await running
                    if time.monotonic()>deadline:self.fail('Primary search was not delivered')
                    await asyncio.sleep(.05)
                await asyncio.sleep(.3)
                pending=await r.profile_work(11,lambda a:a.store.db.in_transaction)
                self.assertFalse(pending);self.assertFalse(running.done())
            finally:r.stopping.set();await asyncio.wait_for(running,20)

    async def test_existing_primary_profile_briefing_keeps_main_runtime_alive(self):
        with tempfile.TemporaryDirectory() as temporary,patch.dict(os.environ,{'JOURNAL_MORNING_BRIEFING':'1'}):
            path=Path(temporary)/'journal-99.sqlite3';key=Fernet.generate_key();account=bot.open_profile(path,key)
            with account.store.db:
                account.store.put(11,'owner')
                account.store.briefing.update(11,time=datetime.now(ZoneInfo('Europe/Moscow')).strftime('%H:%M'))
            account.close();api=fixtures.FakeAPI();r=Runtime(bot,path,key,99,api);running=asyncio.create_task(r.run())
            try:
                r.ingest([fixtures.direct(101,11,'/version')]);deadline=time.monotonic()+10
                while not any('Доброе утро' in s[2].get('text','') for s in api.sent):
                    if running.done():await running
                    if time.monotonic()>deadline:self.fail('Primary briefing was not delivered')
                    await asyncio.sleep(.05)
                await asyncio.sleep(.3);self.assertFalse(running.done())
            finally:
                r.stopping.set();await asyncio.wait_for(running,20)
