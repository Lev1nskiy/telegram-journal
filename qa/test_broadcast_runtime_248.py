"""Медленная массовая отправка и реальная обработка другого профиля параллельно."""
import asyncio
import time
import unittest
from qa import test_concurrency as con


class BroadcastRuntimeTest(unittest.IsolatedAsyncioTestCase):
    asyncSetUp=con.ConcurrentTest.asyncSetUp
    asyncTearDown=con.ConcurrentTest.asyncTearDown
    key_for=con.ConcurrentTest.key_for
    submit=con.ConcurrentTest.submit
    until=con.ConcurrentTest.until
    processed=con.ConcurrentTest.processed
    register=con.ConcurrentTest.register
    consent=con.ConcurrentTest.consent

    async def test_slow_broadcast_keeps_commands_archive_and_tasks_responsive(self):
        await self.consent(11)
        await self.consent(33)
        manager=self.runtime.broadcast
        manager.admins=frozenset({11})
        campaign=manager.create(11)
        manager.content(11,campaign['id'],{'text':'SYNTHETIC BROADCAST'})
        await manager.preview(11,campaign['id'])
        await self.until(lambda:11 not in self.runtime.sending)
        # Пустая обычная очередь даёт worker рассылок право начать отправку.
        for _ in range(400):
            busy=await self.runtime.work(11,lambda a:bool(a.store.db.execute('SELECT 1 FROM queue LIMIT 1').fetchone()))
            if not busy and 11 not in self.runtime.sending:break
            await asyncio.sleep(.02)
        self.assertFalse(busy)
        self.api.waits[11]=asyncio.Event()
        await manager.confirm(11,campaign['id'],manager.get(11,campaign['id'])['revision'])
        await self.until(lambda:manager.db.execute("SELECT 1 FROM jb_deliveries WHERE recipient=11 AND status='SENDING'").fetchone())
        start=time.monotonic()
        for command in ('/version','/help','/files','/search проверка','/runtime_status'):
            self.ident+=1;self.submit(con.direct(self.ident,33,command))
        for kind,text in (('business_message','Купи продукты через час'),
                          ('edited_business_message','Купи продукты через два часа')):
            self.ident+=1
            fields={'text':text} if text else {}
            if kind=='edited_business_message':fields['edit_date']=int(time.time())
            self.submit(con.event(self.ident,33,55,kind,**fields))
        await self.processed()
        await self.until(lambda:any(p.get('chat_id')==33 and con.bot.VERSION in p.get('text','') for _,_,p in self.api.sent))
        self.assertLess(time.monotonic()-start,3)
        self.assertFalse(self.api.waits[11].is_set())
        rows=await self.runtime.work(33,lambda a:a.store.memory.rows(33))
        self.assertTrue(rows)
        self.ident+=1;self.submit(con.event(self.ident,33,55,'deleted_business_messages'))
        await self.processed()
        self.api.waits[11].set()
        await self.until(lambda:manager.stats(11,campaign['id'])['counts'].get('API_ACCEPTED')==2,timeout=15)
        expected='SYNTHETIC BROADCAST'
        if self.runtime.icons.mode!='STANDARD':
            icon=self.runtime.icons.registry.custom('broadcast')
            expected=f'<tg-emoji emoji-id="{icon.custom_id}">{icon.sticker_emoji}</tg-emoji> '+expected
        sent=[p for _,_,p in self.api.sent if p.get('text')==expected]
        self.assertEqual(sorted(p['chat_id'] for p in sent),[11,11,33])
        self.assertTrue(all('business_connection_id' not in p for p in sent))
