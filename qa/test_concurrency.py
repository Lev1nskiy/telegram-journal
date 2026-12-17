"""Real SQLite + bounded runtime + controlled asynchronous Telegram emulator."""
import asyncio
import contextlib
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from cryptography.fernet import Fernet
import httpx

import bot_22_experimental as bot
from journal_runtime import Runtime, Config, Metrics, minimize
from journal_transport import AsyncTelegram


def direct(ident, owner, text):
    return {'update_id': ident, 'message': {'chat': {'id': owner, 'type': 'private'},
            'from': {'id': owner}, 'text': text, 'date': int(time.time())}}


def event(ident, owner, mid, kind='business_message', **fields):
    value = {'business_connection_id': str(owner), 'chat': {'id': 9000+owner, 'type': 'private'},
             'from': {'id': 9000+owner, 'first_name': 'Synthetic'}, 'date': int(time.time()),
             'message_id': mid, **fields}
    if kind == 'deleted_business_messages':
        value['message_ids'] = [mid]
    return {'update_id': ident, kind: value}


class FakeAPI:
    def __init__(self):
        self.metrics = Metrics()
        self.sent = []
        self.waits = {}
        self.errors = {}
        self.connections = {}
        self.closed = False

    async def call(self, method, **params):
        if method == 'getUpdates':
            await asyncio.Future()
        if method == 'getBusinessConnection':
            owner = int(params['business_connection_id'])
            return {'id': str(owner), 'user': {'id': owner}, 'is_enabled': True}
        owner = params.get('chat_id')
        if owner in self.waits:
            await self.waits[owner].wait()
        if self.errors.get(owner):
            raise self.errors.pop(owner)
        self.sent.append((time.monotonic(), method, params))
        return {}

    async def fetch(self, file_id, limit):
        return b'synthetic-file', 'jpg'

    async def close(self):
        self.closed = True


class ConcurrentTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self.keys = {}
        self.key = Fernet.generate_key()
        self.api = FakeAPI()
        self.patcher = patch.object(bot, 'key_for', side_effect=self.key_for)
        self.patcher.start()
        self.runtime = Runtime(bot, self.folder/'journal-99.sqlite3', self.key, 99, self.api)
        self.task = asyncio.create_task(self.runtime.run())
        self.ident = 100

    def key_for(self, ident, _path):
        return self.keys.setdefault(ident, Fernet.generate_key())

    async def asyncTearDown(self):
        for waiter in self.api.waits.values():
            waiter.set()
        self.runtime.stopping.set()
        await asyncio.wait_for(self.task, 15)
        self.patcher.stop()
        self.tmp.cleanup()

    def submit(self, update):
        self.assertTrue(self.runtime.ingest([update]))

    async def until(self, predicate, timeout=5):
        deadline = time.monotonic()+timeout
        while not predicate():
            if self.task.done():
                self.task.result()
                self.fail('Controlled runtime stopped before predicate')
            if time.monotonic() > deadline:
                self.fail('Timed out waiting for controlled runtime')
            await asyncio.sleep(.01)

    async def processed(self):
        await self.runtime.wait_ingress_idle(timeout=120)
        if self.task.done():
            self.task.result()

    async def register(self, owner):
        self.ident += 1
        self.submit(direct(self.ident, owner, '/start'))
        await self.processed()

    async def consent(self, owner):
        await self.register(owner)
        self.ident += 1
        self.submit(direct(self.ident, owner, f'/archive_offer {9000+owner} 7'))
        await self.processed()
        code = await self.runtime.work(owner, lambda a: a.store.get('ja_offer', owner, 9000+owner)['code'])
        self.ident += 1
        self.submit(event(self.ident, owner, 1, text='/archive_consent '+code))
        await self.processed()

    async def test_slow_account_does_not_delay_other_command_or_ingress(self):
        await self.register(11)
        self.api.waits[11] = asyncio.Event()
        self.ident += 1
        self.submit(direct(self.ident, 11, '/help'))
        await self.until(lambda: 11 in self.runtime.sending)
        started = time.monotonic()
        self.ident += 1
        self.submit(direct(self.ident, 33, '/version'))
        await self.until(lambda: any(p.get('chat_id') == 33 and bot.VERSION in p.get('text', '') for _, _, p in self.api.sent))
        self.assertLess(time.monotonic()-started, 1)
        self.assertFalse(self.api.waits[11].is_set())

    async def test_heavy_export_does_not_block_other_account_or_revoke(self):
        await self.consent(11)
        entered, release = threading.Event(), threading.Event()
        original = self.runtime.build
        def slow(account, item):
            if item[-1]:
                entered.set()
                release.wait(5)
            return original(account, item)
        with patch.object(self.runtime, 'build', side_effect=slow):
            self.ident += 1
            self.submit(direct(self.ident, 11, '/archive_export 9011'))
            await self.until(entered.is_set)
            self.ident += 1
            self.submit(direct(self.ident, 33, '/version'))
            await self.until(lambda: any(p.get('chat_id') == 33 for _, _, p in self.api.sent))
            self.ident += 1
            self.submit(direct(self.ident, 11, '/archive_off 9011'))
            await self.processed()
            release.set()
            await self.until(lambda: 11 not in self.runtime.sending)
        self.assertFalse(any(m == 'sendDocument' for _, m, _ in self.api.sent))

    async def test_order_isolation_media_and_replay(self):
        for owner in (11,33):
            await self.consent(owner)
        for owner in (11,33):
            for kind, text in [('business_message','own-'+str(owner)), ('edited_business_message','edited-'+str(owner)),
                               ('deleted_business_messages','')]:
                self.ident += 1
                self.submit(event(self.ident, owner, 2, kind, text=text, edit_date=int(time.time())))
        await self.processed()
        for owner in (11,33):
            count, versions, removed = await self.runtime.work(owner, lambda a: (
                a.store.db.execute('SELECT count(*) FROM ja_messages').fetchone()[0],
                a.store.db.execute('SELECT count(*) FROM ja_versions').fetchone()[0],
                a.store.db.execute('SELECT deleted FROM ja_messages').fetchone()[0]))
            self.assertEqual((count, versions, removed), (1,2,1))
            rows = await self.runtime.work(owner, lambda a: [a.store.unpack(b) for (b,) in a.store.db.execute('SELECT data FROM ja_versions')])
            self.assertIn('own-'+str(owner), repr(rows))
            self.assertNotIn('own-'+str(33 if owner == 11 else 11), repr(rows))
        self.submit(event(self.ident, 33, 2, 'deleted_business_messages'))
        await self.processed()
        self.assertEqual(self.runtime.metrics.counts['handler_errors'], 0)

    async def test_retry_503_and_429_are_persistent_and_local(self):
        await self.register(11)
        self.api.errors[11] = bot.ApiError(429, retry=10)
        self.ident += 1
        self.submit(direct(self.ident,11,'/settings'))
        await self.until(lambda: self.api.metrics.counts['api_429'] == 1)
        self.ident += 1
        self.submit(direct(self.ident,33,'/settings'))
        await self.until(lambda: any(p.get('chat_id')==33 for _,_,p in self.api.sent))
        pending = await self.runtime.work(11, lambda a: a.store.db.execute('SELECT count(*) FROM ja_delivery').fetchone()[0])
        self.assertEqual(pending, 1)
        self.assertFalse(self.runtime.stopping.is_set())
        self.api.errors[33] = bot.ApiError(503, category='timeout')
        self.ident += 1
        self.submit(direct(self.ident,33,'/settings'))
        await self.until(lambda: self.api.metrics.counts['timeouts'] == 1)
        self.assertGreater(self.api.metrics.counts['retries'], 0)

    async def test_delayed_consent_uses_telegram_time_not_handler_time(self):
        await self.register(11)
        self.ident += 1
        self.submit(direct(self.ident,11,'/archive_offer 9011 7'))
        await self.processed()
        code = await self.runtime.work(11, lambda a: a.store.get('ja_offer',11,9011)['code'])
        stamp = int(time.time())-120
        self.ident += 1
        message = event(self.ident,11,1,text='/archive_consent '+code)
        message['business_message']['date'] = stamp
        self.submit(message)
        for offset in (-1,1):
            self.ident += 1
            message = event(self.ident,11,10+offset,text='after' if offset>0 else 'before')
            message['business_message']['date'] = stamp+offset
            self.submit(message)
        await self.processed()
        texts = await self.runtime.work(11, lambda a: [a.store.unpack(b)['message_text'] for (b,) in a.store.db.execute('SELECT data FROM ja_versions')])
        self.assertEqual(texts, ['after'])

    async def test_expired_ingress_reports_fault_and_backpressure_does_not_advance(self):
        self.runtime.config.inbox_count = 1
        self.submit(direct(101,11,'/start'))
        self.assertFalse(self.runtime.ingest([direct(102,33,'/start')]))
        self.assertEqual(self.runtime.central.get('cursor')[0],102)
        await self.processed()
        self.assertGreater(self.runtime.metrics.counts['backpressure'],0)

    async def test_ordinary_media_download_is_encrypted_and_delivered(self):
        await self.consent(11)
        self.ident += 1
        self.submit(event(self.ident,11,2,photo=[{'file_id':'ordinary','file_unique_id':'synthetic'}]))
        await self.processed()
        async def stored():
            return await self.runtime.work(11,lambda a:a.store.db.execute("SELECT count(*) FROM ja_versions WHERE availability='stored'").fetchone()[0])
        for _ in range(300):
            if await stored():
                break
            await asyncio.sleep(.01)
        self.assertEqual(await stored(),1)
        self.ident += 1
        self.submit(event(self.ident,11,2,'deleted_business_messages'))
        await self.until(lambda:any(method=='sendPhoto' for _,method,_ in self.api.sent),timeout=8)
        payload=next(p for _,method,p in self.api.sent if method=='sendPhoto')
        self.assertEqual(payload['_upload'][2],b'synthetic-file')
        encrypted=await self.runtime.work(11,lambda a:a.store.db.execute('SELECT media FROM ja_versions').fetchone()[0])
        self.assertNotIn(b'synthetic-file',encrypted)

    async def test_message_from_before_consent_same_second_is_not_imported_by_edit(self):
        await self.register(11)
        self.ident+=1
        self.submit(direct(self.ident,11,'/archive_offer 9011 7'))
        await self.processed()
        code=await self.runtime.work(11,lambda a:a.store.get('ja_offer',11,9011)['code'])
        stamp=int(time.time())
        self.ident+=1
        confirmation=event(self.ident,11,100,text='/archive_consent '+code)
        confirmation['business_message']['date']=stamp
        self.submit(confirmation)
        self.ident+=1
        previous=event(self.ident,11,99,'edited_business_message',text='must not import',edit_date=stamp+1)
        previous['edited_business_message']['date']=stamp
        self.submit(previous)
        await self.processed()
        count=await self.runtime.work(11,lambda a:a.store.db.execute('SELECT count(*) FROM ja_messages').fetchone()[0])
        self.assertEqual(count,0)

    async def test_multiple_batched_events_same_account_have_one_writer(self):
        await self.consent(11)
        batch = []
        for mid in range(2,52):
            self.ident += 1
            batch.append(event(self.ident,11,mid,text=str(mid)))
        self.assertTrue(self.runtime.ingest(batch))
        await self.processed()
        count = await self.runtime.work(11,lambda a:a.store.db.execute('SELECT count(*) FROM ja_messages').fetchone()[0])
        self.assertEqual(count,50)
        self.assertEqual(self.runtime.metrics.counts['handler_errors'],0)


class TransportTest(unittest.IsolatedAsyncioTestCase):
    async def test_pool_api_errors_and_safe_messages(self):
        metrics = Metrics()
        def handler(request):
            if request.url.path.endswith('getMe'):
                return httpx.Response(200,json={'ok':True,'result':{'id':99}})
            return httpx.Response(503,json={'ok':False,'error_code':503})
        api = AsyncTelegram('SECRET_TOKEN',bot.ApiError,metrics,transport=httpx.MockTransport(handler))
        try:
            self.assertEqual(await api.call('getMe'),{'id':99})
            with self.assertRaises(bot.ApiError) as error:
                await api.call('sendMessage',chat_id=11,text='private')
            self.assertNotIn('SECRET',str(error.exception))
        finally:
            await api.close()

    async def test_protected_spool_does_not_keep_content_or_file_id(self):
        message = {'has_protected_content':True,'message_id':1,'photo':[{'file_id':'SECRET'}],'caption':'PRIVATE'}
        self.assertNotIn('SECRET',repr(minimize(message)))
        self.assertNotIn('PRIVATE',repr(minimize(message)))
