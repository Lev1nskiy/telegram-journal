"""2.4.3 product access tests. No Telegram account/network or live data."""
import asyncio
from contextlib import closing
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from cryptography.fernet import Fernet
import bot_22_experimental as bot
from journal_access import DEFAULTS, valid_connection
from journal_runtime import Runtime, Metrics
from qa.test_concurrency import FakeAPI, direct, event


class NativeAccessTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'app.sqlite3';self.key=Fernet.generate_key()
        self.account=bot.open_profile(self.path,self.key);self.addCleanup(lambda:self.account.close())
        self.store=self.account.store;self.now=int(time.time())
        with self.store.db:
            self.store.put(11,'owner')
        self.connection('11')

    def connection(self,cid,enabled=True,**fields):
        self.handle({'business_connection':{'id':cid,'user':{'id':11},'user_chat_id':11,
                    'date':self.now,'rights':{'can_reply':False,'can_read_messages':False},
                    'is_enabled':enabled,**fields}})

    def handle(self,payload):
        with self.store.db:
            bot.handle(self.store,payload,None,None,received_at=self.now)

    def message(self,mid=1,kind='business_message',**fields):
        payload=event(100,11,mid,kind,**fields)[kind]
        payload['date']=self.now
        if kind=='deleted_business_messages' and 'message_ids' in fields:
            payload['message_ids']=fields['message_ids']
        self.handle({kind:payload})

    def command(self,text):
        self.handle(direct(100,11,text) | {'update_id':100})

    def jobs(self):
        return [self.store.unpack(blob) for (blob,) in self.store.db.execute('SELECT job FROM queue')]

    def texts(self):
        jobs=self.jobs()
        with self.store.db:self.store.db.execute('DELETE FROM queue')
        return '\n'.join(payload.get('text','') for _,payload in jobs)

    def test_first_event_auto_discovers_stores_and_stays_silent(self):
        self.texts();self.message(text='ordinary native message')
        policy=self.store.archive.policy(11,9011)
        self.assertEqual(policy['days'],DEFAULTS['retention_days'])
        self.assertEqual(policy['source'],'telegram_native')
        self.assertEqual(self.store.archive.version(1)['message_text'],'ordinary native message')
        self.assertEqual(self.jobs(),[])
        self.assertIsNone(self.store.get('ja_offer',11,9011))
        self.command('/dialogs');self.assertIn('9011',self.texts())

    def test_edit_without_original_and_repeated_caption_edit(self):
        self.texts()
        self.message(kind='edited_business_message',caption='new caption',edit_date=self.now+1,
                     photo=[{'file_id':'ordinary'}])
        self.message(kind='edited_business_message',caption='new caption',edit_date=self.now+1,
                     photo=[{'file_id':'ordinary'}])
        notices=[p for m,p in self.jobs() if m=='sendMessage']
        self.assertEqual(len(notices),1)
        self.assertIn('Предыдущая версия не получена',notices[0]['text'])
        self.assertIn('new caption',notices[0]['text'])
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM ja_versions').fetchone()[0],1)

    def test_unknown_batch_delete_is_deduplicated_and_does_not_invent_author(self):
        self.texts()
        self.message(kind='deleted_business_messages',message_ids=[1,2,2])
        self.message(kind='deleted_business_messages',message_ids=[1,2])
        self.assertEqual(len(self.jobs()),2)
        notice=self.texts()
        self.assertIn('Автор неизвестен',notice);self.assertIn('Удаление зарегистрировано',notice)
        self.assertIn('Копии нет',notice);self.assertNotIn('удалил',notice)

    def test_own_edit_is_quiet_but_own_delete_notifies(self):
        self.texts()
        self.message(text='own',**{'from':{'id':11,'first_name':'Owner','username':'own'}})
        self.message(kind='edited_business_message',text='own changed',edit_date=self.now+1,
                     **{'from':{'id':11,'first_name':'Owner','username':'own'}})
        self.assertEqual(self.jobs(),[])
        self.message(kind='deleted_business_messages',message_ids=[1])
        notice=self.texts();self.assertIn('own changed',notice);self.assertIn('@own',notice)

    def test_old_denial_and_retention_are_never_reset_by_event_or_reconnect(self):
        with self.store.db:
            self.store.put({'mode':'blocked'},'ja_policy',11,9011)
            self.store.put({'mode':'active','cid':'11','since':self.now-10,'days':7},'ja_policy',11,9012)
        self.message(text='not stored')
        self.connection('11',False);self.connection('new')
        self.message(text='still blocked',business_connection_id='new')
        self.message(text='allowed old policy',business_connection_id='new',chat={'id':9012,'type':'private'},
                     **{'from':{'id':9012}})
        self.assertEqual(self.store.archive.policy(11,9011),{'mode':'blocked'})
        self.assertEqual(self.store.archive.policy(11,9012)['days'],7)
        self.assertEqual(self.store.archive.policy(11,9012)['since'],self.now-10)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM ja_versions').fetchone()[0],1)

    def test_disconnect_blocks_queued_exports_search_and_file_results(self):
        self.message(text='private match');self.message(kind='edited_business_message',text='new match',edit_date=self.now+1)
        self.command('/archive_export 9011')
        self.assertTrue(self.store.db.execute('SELECT count(*) FROM ja_queue').fetchone()[0])
        self.connection('11',False)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM ja_queue').fetchone()[0],0)
        self.texts();self.command('/search match')
        self.assertNotIn('private match',self.texts())
        self.command('/archive_export 9011');self.assertNotIn('_archive_csv',repr(self.jobs()))
        self.assertFalse(any(m=='sendDocument' for m,_ in self.jobs()))

    def test_media_result_after_disconnect_is_discarded(self):
        self.message(photo=[{'file_id':'ordinary'}])
        self.connection('11',False)
        class Result:
            def result(self):return b'ordinary bytes','jpg'
        self.store.archive.finish_fetch(1,Result(),self.now)
        self.assertIsNone(self.store.db.execute('SELECT media FROM ja_versions').fetchone()[0])

    def test_reconnect_keeps_prior_versions_searchable_without_changing_deadlines(self):
        self.message(text='before reconnect')
        deadline=self.store.db.execute('SELECT retain_until FROM ja_messages').fetchone()[0]
        self.connection('11',False);self.connection('new')
        self.message(mid=2,text='after reconnect',business_connection_id='new')
        self.texts();self.command('/search reconnect');text=self.texts()
        self.assertIn('before reconnect',text);self.assertIn('after reconnect',text)
        self.assertEqual(self.store.db.execute('SELECT retain_until FROM ja_messages WHERE id=1').fetchone()[0],deadline)
        self.command('/archive_export_csv 9011')
        item=self.store.db.execute('SELECT id,job FROM queue ORDER BY id DESC LIMIT 1').fetchone()
        payload=self.store.unpack(item[1])[1]
        override,upload=self.store.archive.outgoing(item[0],payload)
        self.assertEqual(override,'sendDocument');self.assertIn(b'before reconnect',upload[2])

    def test_standard_start_help_and_privacy_have_no_manual_offer_or_timer_flow(self):
        self.texts()
        for cmd in ('/start','/start bizChat9011','/help','/version','/privacy','/consent','/archive_privacy'):
            self.command(cmd)
            jobs = self.jobs()
            with self.store.db:
                self.store.db.execute('DELETE FROM queue')
            text = '\n'.join(p.get('text', '') for _, p in jobs)
            self.assertNotIn('/archive_offer', text)
            self.assertNotIn('/timer', text)
            if cmd == '/privacy':
                self.assertEqual(text, '')
                self.assertEqual([m for m, _ in jobs], ['sendDocument'])
            elif cmd == '/consent':
                self.assertTrue(text)
                self.assertEqual([m for m, _ in jobs], ['sendMessage', 'sendDocument'])
            else:
                self.assertTrue(text)
        self.command('/start');self.assertIn('Автоматизация чатов',self.texts())

    def test_native_memory_is_permanent_and_no_manual_switch(self):
        self.message(text='Напомни завтра в 18:00 отправить отчёт',**{'from':{'id':11}})
        self.assertEqual(len(self.store.memory.pending(11)),1)
        # Per-dialog toggles were removed: /memory_off is inert and Memory keeps running.
        self.command('/memory_off 9011')
        self.message(mid=2,text='Напомни завтра в 19:00 отправить отчёт',**{'from':{'id':11}})
        self.assertEqual(len(self.store.memory.pending(11)),2)
        self.assertIsNone(self.store.get('memory_optout',11,9011))
        # The only way to stop processing is revoking the archived dialog.
        self.command('/archive_delete 9011')
        self.assertEqual(self.store.memory.pending(11),[])

    def test_ordinary_media_matrix_and_protected_payload_are_separate(self):
        for i,field in enumerate(bot.MEDIA,1):
            media={'file_id':'ordinary-'+field,'file_unique_id':'synthetic'}
            self.message(mid=i,**{field:[media] if field=='photo' else media})
        self.message(mid=99,caption='protected',has_protected_content=True,photo=[{'file_id':'RESTRICTED'}])
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM ja_versions WHERE availability='pending'").fetchone()[0],8)
        protected=self.store.archive.version(9)
        self.assertIsNone(protected['file_id']);self.assertIsNone(protected['message_text'])
        self.assertNotIn(b'ordinary-',self.path.read_bytes())

    def test_migrated_old_boolean_rebinds_only_after_verified_new_connection(self):
        with self.store.db:
            self.store.put(True,'conn','legacy')
            self.store.put({'mode':'active','cid':'legacy','since':self.now-100,'days':3},'ja_policy',11,9011)
        self.connection('new')
        self.message(text='new allowed',business_connection_id='new')
        self.assertEqual(self.store.archive.policy(11,9011)['cid'],'new')
        self.assertEqual(self.store.archive.policy(11,9011)['days'],3)
        self.assertFalse(self.store.get('conn','legacy'))
        self.assertEqual(self.store.archive.version(1)['message_text'],'new allowed')

    def test_old_archive_is_listed_without_a_fresh_message(self):
        with self.store.db:
            self.store.put({'mode':'active','cid':'11','since':0,'days':7},'ja_policy',11,9011)
            message=event(100,11,1,text='old stored')['business_message']
            self.store.archive.capture(11,self.store.archive.scope(11,9011),'business_message',message,
                                       self.store.archive.policy(11,9011),self.now)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM jn_dialogs').fetchone()[0],0)
        self.command('/dialogs');self.assertIn('9011',self.texts())


    def test_invalid_connection_cannot_change_owner_or_enable_anything(self):
        for conn in ({'id':'x','user':{'id':33},'is_enabled':True},
                     {'id':'x','user':{'id':11},'is_enabled':'true'},
                     {'id':'x','user':{'id':11},'is_enabled':True,'rights':{'can_reply':'yes'}}):
            self.assertFalse(valid_connection(conn,'x',11))
            self.assertFalse(self.store.archive.access.remember(conn,self.now))
        self.assertIsNone(self.store.get('conn','x'));self.assertEqual(self.store.get('owner'),11)

    def test_unverified_and_stale_connection_events_report_pause_without_resetting_policy(self):
        self.texts()
        self.message(mid=1,text='on initial 11')
        with self.store.db:
            self.store.put(True,'conn','unverified')
        self.message(mid=2,text='from unverified',business_connection_id='unverified')
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM ja_versions').fetchone()[0],1)
        self.command('/archive_status 9011')
        paused=self.texts()
        self.assertIn('Запись приостановлена',paused)
        self.assertIn('Прежний архив доступен',paused)

        self.now+=10
        self.connection('22')
        self.message(mid=3,text='on verified 22',business_connection_id='22')
        self.assertEqual(self.store.archive.policy(11,9011)['cid'],'22')
        self.command('/archive_status 9011')
        self.assertIn('Запись: активна',self.texts())

        # Stale event with older connection snapshot must not reset 22 or pause status.
        with self.store.db:
            self.store.put(True,'conn','11')
        self.message(mid=4,text='stale from 11',business_connection_id='11')
        self.assertEqual(self.store.archive.policy(11,9011)['cid'],'22')
        self.command('/archive_status 9011')
        self.assertIn('Запись: активна',self.texts())


class NativeRuntimeTest(unittest.IsolatedAsyncioTestCase):
    async def run_case(self,case):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);keys={};api=FakeAPI()
            with patch.object(bot,'key_for',side_effect=lambda k,p:keys.setdefault(k,Fernet.generate_key())):
                key=Fernet.generate_key()
                with closing(sqlite3.connect(root/'journal-99.sqlite3')) as db:
                    initial=bot.Store(db,key)
                    with db:initial.put(11,'owner')
                r=Runtime(bot,root/'journal-99.sqlite3',key,99,api)
                task=asyncio.create_task(r.run())
                async def ingest(updates):
                    self.assertTrue(r.ingest(updates))
                    for _ in range(500):
                        if r.db.execute('SELECT count(*) FROM jr_inbox').fetchone()[0]==0:return
                        await asyncio.sleep(.01)
                    self.fail('inbox timeout')
                try:await case(r,api,ingest)
                finally:r.stopping.set();await asyncio.wait_for(task,15)

    async def test_primary_and_new_users_auto_route_without_offers_and_remain_isolated(self):
        async def case(r,api,ingest):
            await ingest([direct(101,11,'/start'),direct(102,33,'/start')])
            await ingest([event(103,11,1,text='secret-11'),event(104,33,1,text='secret-33')])
            await ingest([event(105,11,1,'edited_business_message',text='edit-11',edit_date=int(time.time())+1),
                          event(106,33,1,'edited_business_message',text='edit-33',edit_date=int(time.time())+1)])
            for owner in (11,33):
                versions=await r.work(owner,lambda a:[a.store.unpack(b)['message_text'] for (b,) in a.store.db.execute('SELECT data FROM ja_versions')])
                self.assertEqual(versions,['secret-'+str(owner),'edit-'+str(owner)])
                self.assertEqual(await r.work(owner,lambda a:a.store.archive.policy(owner,9000+owner)['days']),30)
            self.assertEqual(r.metrics.counts['handler_errors'],0)
        await self.run_case(case)

    async def test_archive_delete_alias_clears_pending_inbox_and_keeps_denial(self):
        async def case(r,api,ingest):
            await ingest([direct(101,11,'/start'),event(102,11,1,text='private')])
            pending=event(104,11,2,text='must be discarded')
            self.assertTrue(r.ingest([direct(103,11,'/archive_delete 9011'),pending]))
            # Keep the pending message out of the scheduler while testing the
            # same process_row revocation path used by production.
            with r.db:r.db.execute('UPDATE jr_inbox SET due=? WHERE id=104',(time.time()+1000,))
            for _ in range(300):
                if r.db.execute('SELECT count(*) FROM jr_inbox').fetchone()[0]==0:break
                await asyncio.sleep(.01)
            self.assertEqual(r.db.execute('SELECT count(*) FROM jr_inbox').fetchone()[0],0)
            self.assertEqual(await r.work(11,lambda a:a.store.db.execute('SELECT count(*) FROM ja_versions').fetchone()[0]),0)
            self.assertEqual(await r.work(11,lambda a:a.store.archive.policy(11,9011)),{'mode':'blocked'})
        await self.run_case(case)

    async def test_background_resolver_disable_cancels_export_without_event(self):
        async def case(r,api,ingest):
            await ingest([direct(101,11,'/start'),event(102,11,1,text='private')])
            original=api.call
            async def disabled(method,**params):
                if method=='getBusinessConnection':return {'id':'11','user':{'id':11},'is_enabled':False}
                return await original(method,**params)
            api.call=disabled
            await ingest([direct(103,11,'/archive_export 9011')])
            for _ in range(250):
                if await r.work(11,lambda a:a.store.get('conn','11')) is False:break
                await asyncio.sleep(.01)
            self.assertFalse(await r.work(11,lambda a:a.store.get('conn','11')))
            self.assertFalse(any(method=='sendDocument' for _,method,_ in api.sent))
        await self.run_case(case)

    async def test_stale_get_cannot_overwrite_newer_disconnect(self):
        async def case(r,api,ingest):
            await ingest([direct(101,11,'/start'),event(102,11,1,text='private')])
            entered,release=asyncio.Event(),asyncio.Event();original=api.call
            async def delayed(method,**params):
                if method=='getBusinessConnection':
                    entered.set();await release.wait()
                    return {'id':'11','user':{'id':11},'is_enabled':True}
                return await original(method,**params)
            api.call=delayed
            request=asyncio.create_task(r.refresh_access(11,'11',force=True));await entered.wait()
            await ingest([{'update_id':103,'business_connection':{'id':'11','user':{'id':11},'is_enabled':False}}])
            release.set();self.assertFalse(await request)
            self.assertFalse(await r.work(11,lambda a:a.store.get('conn','11')))
        await self.run_case(case)
