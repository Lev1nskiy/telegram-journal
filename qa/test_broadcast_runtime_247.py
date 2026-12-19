"""Real durable inbox/profile workers/outbox and campaign queue, mocked Telegram."""
import unittest
from qa import test_concurrency as con


class BroadcastRuntimeTest(unittest.IsolatedAsyncioTestCase):
    asyncSetUp=con.ConcurrentTest.asyncSetUp
    asyncTearDown=con.ConcurrentTest.asyncTearDown
    key_for=con.ConcurrentTest.key_for
    submit=con.ConcurrentTest.submit
    until=con.ConcurrentTest.until
    processed=con.ConcurrentTest.processed

    async def test_admin_draft_confirm_and_delivery_while_other_account_responds(self):
        self.runtime.broadcast.admins=frozenset({11})
        original=self.api.call
        async def receipt(method,**params):
            result=await original(method,**params)
            if method in ("sendMessage","editMessageText"):
                return {"chat":{"id":params["chat_id"]},"message_id":params.get("message_id",9)}
            return result
        self.api.call=receipt
        self.submit(con.direct(101,11,'/start'));self.submit(con.direct(102,12,'/start'))
        await self.processed()
        self.submit(con.event(103,11,1,text='обычный текст'));self.submit(con.event(104,12,1,text='обычный текст'))
        await self.processed()
        self.submit(con.direct(105,11,'/broadcast news'));await self.processed()
        self.submit(con.direct(106,11,'Синтетическая новость'));await self.processed()
        await self.until(lambda:any('Подтвердить' in str(p.get('reply_markup')) for _,method,p in self.api.sent))
        preview=next(p for _,method,p in self.api.sent if 'Подтвердить' in str(p.get('reply_markup')))
        data=preview['reply_markup']['inline_keyboard'][0][0]['callback_data']
        import asyncio
        from journal_screen import current
        for _ in range(100):
            screen=await self.runtime.profile_work(11,lambda a:current(a.store,11,99))
            if data in screen.get("buttons",[]):break
            await asyncio.sleep(.01)
        self.assertIn(data,screen["buttons"])
        self.assertEqual(preview["message_id"],9)
        self.assertIn("Синтетическая новость",preview["text"])
        self.submit({'update_id':107,'callback_query':{'id':'synthetic','data':data,'from':{'id':11},
                     'message':{'message_id':9,'chat':{'id':11,'type':'private'},'from':{'id':99,'is_bot':True}}}})
        self.submit(con.direct(108,12,'/version'));await self.processed()
        await self.until(lambda:self.runtime.db.execute("SELECT count(*) FROM jb_deliveries WHERE status='API_ACCEPTED'").fetchone()[0]==2)
        self.assertTrue(any(p.get('chat_id')==12 and 'Journal' not in p.get('text','') and 'Журнал' in p.get('text','') for _,method,p in self.api.sent))
        expected='Синтетическая новость'
        if self.runtime.icons.mode!='STANDARD':
            icon=self.runtime.icons.registry.custom('broadcast')
            expected=f'<tg-emoji emoji-id="{icon.custom_id}">{icon.sticker_emoji}</tg-emoji> '+expected
        sent=[p for _,method,p in self.api.sent if p.get('text')==expected]
        # Объединённое превью редактируется один раз. В рассылке два независимых получателя.
        self.assertEqual(sum('Подтвердить' in str(p.get('reply_markup')) for _,m,p in self.api.sent),1)
        self.assertEqual(sorted(p['chat_id'] for p in sent),[11,12])
        self.assertTrue(all('business_connection_id' not in p for p in sent))

    async def test_ordinary_user_cannot_create_a_campaign_via_inbox(self):
        self.submit(con.direct(101,11,'/start'));await self.processed()
        self.submit(con.direct(102,11,'/broadcast news'));await self.processed()
        self.assertEqual(self.runtime.db.execute('SELECT count(*) FROM jb_campaigns').fetchone()[0],0)
