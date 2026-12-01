"""Campaign persistence and mock recipients/transport. No real Telegram delivery."""
import asyncio
import sqlite3
import time
import unittest
from types import SimpleNamespace
from cryptography.fernet import Fernet
import bot_22_experimental as bot
from journal_broadcast import BroadcastManager, profile_facts, payload_from


class EmptyDB:
    def execute(self,*args):return SimpleNamespace(fetchone=lambda:None)
    def __enter__(self):return self
    def __exit__(self,*args):return False


class Profile:
    def __init__(self,owner):
        self.values={('owner',):owner,('broadcast_started',owner):True,('jn_connections',):['connection-'+str(owner)],('conn','connection-'+str(owner)):True}
        self.db=EmptyDB()
    def get(self,*key):return self.values.get(key)
    def put(self,value,*key,**kwargs):self.values[key]=value


class CampaignTest(unittest.IsolatedAsyncioTestCase):
    def fixture(self,count=10):
        db=sqlite3.connect(':memory:');self.addCleanup(db.close)
        central=bot.Store(db,Fernet.generate_key())
        db.execute('CREATE TABLE journal_accounts(user_id INTEGER PRIMARY KEY,next_tick INTEGER)')
        db.executemany('INSERT INTO journal_accounts VALUES (?,0)',((i, ) for i in range(1,count+1)))
        profiles={i:SimpleNamespace(store=Profile(i)) for i in range(1,count+1)}
        calls=[];errors=[]
        async def call(method,**payload):
            calls.append((method,payload))
            if errors:raise errors.pop(0)
            return {'message_id':len(calls)}
        async def work(owner,fn,*args):return fn(profiles[owner],*args)
        async def refresh(*a,**kw):return True
        runtime=SimpleNamespace(central=central,db=db,bot=bot,bot_id=123,work=work,refresh_access=refresh,
                                api=SimpleNamespace(call=call),metrics=SimpleNamespace(count=lambda *a:None))
        manager=BroadcastManager(runtime,{99})
        # UI enqueue is tested separately from the campaign transport.
        async def enqueue(owner,method,payload):calls.append(('preview:'+method,dict(payload,chat_id=owner)))
        manager.enqueue=enqueue
        return manager,profiles,calls,errors

    async def campaign(self,m,category='news'):
        campaign=m.create(99,category);ident=campaign['id']
        m.content(99,ident,{'text':'Синтетическая новость'})
        await m.preview(99,ident);return m.get(99,ident)

    async def test_explicit_preview_confirmation_and_duplicate_confirmation(self):
        m,p,c,e=self.fixture();d=await self.campaign(m)
        self.assertEqual(m.db.execute('SELECT count(*) FROM jb_deliveries').fetchone()[0],0)
        with self.assertRaises(ValueError):await m.confirm(99,d['id'],d['revision']-1)
        await m.confirm(99,d['id'],d['revision'])
        with self.assertRaises(ValueError):await m.confirm(99,d['id'],d['revision'])
        self.assertEqual(m.stats(99,d['id'])['total'],10)

    async def test_administrator_checks_cover_every_mutation_and_read(self):
        m,p,c,e=self.fixture();d=await self.campaign(m)
        for fn,args in [(m.get,(1,d['id'])),(m.stats,(1,d['id'])),(m.cancel,(1,d['id'])),
                        (m.create,(1,)),(m.content,(1,d['id'],{'text':'x'})),(m.schedule,(1,d['id'],time.time()+100))]:
            with self.assertRaises(PermissionError):fn(*args)
        with self.assertRaises(PermissionError):await m.preview(1,d['id'])
        with self.assertRaises(PermissionError):await m.confirm(1,d['id'],d['revision'])

    async def test_send_time_rechecks_unsubscribe_start_and_connection(self):
        m,p,c,e=self.fixture();d=await self.campaign(m);await m.confirm(99,d['id'],d['revision']);c.clear()
        p[1].store.put({'news':False},'broadcast_preferences',1)
        p[2].store.put(False,'broadcast_started',2)
        p[3].store.put(False,'conn','connection-3')
        for _ in range(10):await m.step()
        self.assertEqual(len(c),7);self.assertEqual(m.stats(99,d['id'])['counts'],{'API_ACCEPTED':7,'SKIPPED':3})
        self.assertEqual({v['chat_id'] for method,v in c},set(range(4,11)))
        self.assertTrue(all('business_connection_id' not in v for method,v in c))

    async def test_timeout_unknown_is_not_retried_on_restart(self):
        m,p,c,e=self.fixture(1);d=await self.campaign(m);await m.confirm(99,d['id'],d['revision']);c.clear()
        e.append(bot.ApiError(503,category='timeout'));await m.step()
        self.assertEqual(m.stats(99,d['id'])['counts'],{'UNKNOWN_DELIVERY':1})
        restored=BroadcastManager(m.runtime,{99});await restored.step();self.assertEqual(len(c),1)

    async def test_429_backoff_and_403_blocked(self):
        m,p,c,e=self.fixture(2);d=await self.campaign(m);await m.confirm(99,d['id'],d['revision']);c.clear()
        e.append(bot.ApiError(429,10));await m.step()
        self.assertEqual(m.stats(99,d['id'])['counts'].get('RETRY'),1)
        e.append(bot.ApiError(403));await m.step()
        self.assertTrue(p[2].store.get('broadcast_blocked',2))
        self.assertEqual(m.stats(99,d['id'])['counts'].get('FAILED'),1)

    async def test_cancel_schedule_and_restart_sending_uncertainty(self):
        m,p,c,e=self.fixture();d=await self.campaign(m)
        m.schedule(99,d['id'],time.time()+1000);await m.preview(99,d['id']);d=m.get(99,d['id'])
        await m.confirm(99,d['id'],d['revision']);c.clear();await m.step();self.assertEqual(c,[])
        m.db.execute("UPDATE jb_deliveries SET status='SENDING' WHERE recipient=1")
        restored=BroadcastManager(m.runtime,{99});self.assertEqual(restored.stats(99,d['id'])['counts'].get('UNKNOWN_DELIVERY'),1)
        restored.cancel(99,d['id']);await restored.step();self.assertEqual(c,[])
        self.assertEqual(restored.stats(99,d['id'])['state'],'CANCELLED')

    async def test_10_100_1000_10000_recipient_queue_is_bounded_and_unique(self):
        for count in (10,100,1000,10000):
            with self.subTest(count=count):
                m,p,c,e=self.fixture(count);d=await self.campaign(m);await m.confirm(99,d['id'],d['revision'])
                self.assertEqual(m.stats(99,d['id'])['total'],count)
                self.assertEqual(m.db.execute('SELECT count(DISTINCT recipient) FROM jb_deliveries').fetchone()[0],count)

    async def test_buttons_and_content_mutation_invalidate_preview(self):
        m,p,c,e=self.fixture();d=await self.campaign(m)
        with self.assertRaises(ValueError):m.add_button(99,d['id'],'Подробнее','javascript:alert(1)')
        m.add_button(99,d['id'],'Подробнее','https://example.org')
        with self.assertRaises(ValueError):await m.confirm(99,d['id'],d['revision'])
        self.assertEqual(m.get(99,d['id'])['payload']['reply_markup']['inline_keyboard'][0][0]['url'],'https://example.org')

    async def test_text_photo_video_document_and_caption_entities(self):
        for medium,method in [('photo','sendPhoto'),('video','sendVideo'),('document','sendDocument')]:
            attachment={'file_id':'synthetic-file-id'}
            msg={medium:[attachment] if medium=='photo' else attachment,'caption':'Текст','caption_entities':[{'type':'bold','offset':0,'length':5}]}
            actual,payload=payload_from(msg);self.assertEqual(actual,method);self.assertEqual(payload[medium],'synthetic-file-id')
            self.assertEqual(payload['caption_entities'],msg['caption_entities'])
        self.assertEqual(payload_from({'text':'ссылка https://example.org'})[0],'sendMessage')

if __name__=='__main__':unittest.main()
