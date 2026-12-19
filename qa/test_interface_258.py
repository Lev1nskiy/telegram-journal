"""Регрессия личного экрана и взаимодействий, без сетевых обращений."""
import sqlite3
import unittest
from cryptography.fernet import Fernet
import bot_22_experimental as bot
from journal_icons import IconDispatch
import journal_screen as ui
from qa import test_concurrency as fixtures, test_broadcast_247 as broadcasts, test_delivery_251 as delivery


def message(text):
    return dict(fixtures.direct(1,11,text)["message"],message_id=901)


def query(data, owner=11, mid=80, bot_id=99, ident="q"):
    return dict(id=ident, data=data, **{"from":{"id":owner}},
                message={"from":{"id":bot_id,"is_bot":True},"chat":{"id":owner,"type":"private"},"message_id":mid})


class Navigation(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.key=Fernet.generate_key()
        self.store=bot.Store(self.db,self.key)
        self.db.execute("CREATE TABLE jr_priority(id INTEGER PRIMARY KEY, priority INTEGER, created REAL)")

    def test_persistent_screen(self):
        saved=None
        for i in range(600):
            name=("start","tasks","settings","help","version","files")[i%6]
            if i==60:
                self.db.commit()
                self.store=bot.Store(self.db,self.key)
            state=ui.current(self.store,11,99)
            if i==0:
                update={"message":message("/start")}
            elif i%6==1:
                data=next(d for d in state["buttons"] if d.endswith(":tasks"))
                saved=data
                update={"callback_query":query(data)}
            elif i%6==3:
                update={"callback_query":query(next(d for d in state["buttons"] if d.endswith(":back")))}
                name="tasks"
            else:
                update={"message":message("/"+name)}
            _,meta=ui.begin(self.store,11,99,dict(update,update_id=i))
            self.assertEqual(meta["section"],name)
            boundary=self.db.execute("select coalesce(max(id),0) from queue").fetchone()[0]
            self.store.send("sendMessage",chat_id=11,text=name)
            ui.capture(self.store,11,99,boundary,meta)
            method,payload=self.store.unpack(self.db.execute("select job from queue order by id desc").fetchone()[0])
            method,params=ui.build(self.store,11,99,method,payload)
            self.assertEqual(method,"editMessageText" if i else "sendMessage")
            self.assertFalse(any(k.startswith('_') for k in params))
            ui.delivered(self.store,11,99,meta,params,dict(chat={"id":11},message_id=80))
            self.assertEqual(ui.current(self.store,11,99)['revision'],i+1)
        for q in (query(saved),query(saved,22),query(saved,mid=99),query(saved,bot_id=111)):
            self.assertIsNone(ui.begin(self.store,11,99,{"callback_query":q})[1])
        self.assertFalse(ui.current(self.store,22,99))
        self.assertFalse(ui.current(self.store,11,100))

    def test_cleanup_allowlist(self):
        for name in ui.NAV:
            self.assertEqual(ui.clean_id(message('/'+name),11),901)
        for text in ("/login","/login@journal_bot","/stories_off","/login_2fa","/task_edit 1 x",
                     "/search запрос","/files 42","/start payload","/timer 123 5"):
            self.assertEqual(ui.clean_id(message(text),11),901,text)
        for text in ("отправь отчёт","/unknown"," /help","/login foo","/help лишнее"):
            self.assertIsNone(ui.clean_id(message(text),11),text)
        for field in ("reply_to_message","forward_origin","business_connection_id","voice","photo","document","via_bot","video_note"):
            self.assertIsNone(ui.clean_id(dict(message("/start"),**{field:{}}),11))
        self.assertIsNone(ui.clean_id(message("/start"),12))
        self.assertIsNone(ui.begin(self.store,11,99,{"business_message":message("/help")})[1])

    def test_stale_screen_builds_new_message_and_retires_old(self):
        self.store.put(dict(owner=11,chat_id=11,bot=99,message_id=80,section="tasks",
                            history=[],buttons=[],revision=4,updated=1,stale=True,seen_id=80),
                       "screen",99,11)
        self.store.send("sendMessage",chat_id=11,text="Статус")
        method,payload=self.store.unpack(self.db.execute("select job from queue order by id desc").fetchone()[0])
        meta=dict(section="login",history=[],cleanup=None,source=None,seen_id=81)
        method,params=ui.build(self.store,11,99,method,dict(payload,_screen=meta))
        self.assertEqual(method,"sendMessage")
        self.assertNotIn("message_id",params)
        self.assertTrue(meta["replacement"])
        self.assertEqual(meta["retire"],80)
        ui.delivered(self.store,11,99,meta,params,{"chat":{"id":11},"message_id":90})
        state=ui.current(self.store,11,99)
        self.assertEqual((state["message_id"],state["stale"],state["seen_id"]),(90,False,90))
        jobs=[self.store.unpack(row[0]) for row in self.db.execute("select job from queue order by id")]
        self.assertIn(["deleteMessage",{"chat_id":11,"message_id":80}],jobs)

    def test_icons(self):
        icons=IconDispatch.configured()
        self.assertTrue(icons.available)
        for action in ("short","full"):
            p=dict(text="😀 пример",entities=[dict(type="bold",offset=3,length=6)],
                   reply_markup={"inline_keyboard":[[{"text":"Подробнее","callback_data":"jbp:0123456789ab:"+action}]]})
            rich=icons.compose(p,"broadcast")
            self.assertIn("icon_custom_emoji_id",rich["reply_markup"]["inline_keyboard"][0][0])
            self.assertEqual(rich["text"][-len(p["text"]):],p["text"])
            self.assertNotIn("parse_mode",rich)
            self.assertEqual(IconDispatch(icons.registry,mode="STANDARD").compose(p,"broadcast"),p)
            p.update(text="Ссылка",entities=[dict(type="text_link",url="https://example.org",offset=0,length=6)])
            rich=icons.compose(p,"broadcast")
            self.assertEqual(rich["entities"][0]["type"],"custom_emoji")
            e=rich["entities"][1]
            self.assertEqual(rich["text"].encode("utf-16-le")[2*e["offset"]:].decode("utf-16-le"),"Ссылка")


class Interactions(unittest.IsolatedAsyncioTestCase):
    fixture=broadcasts.CampaignTest.fixture

    async def test_real_receipt_binding(self):
        m,_,calls,errors=self.fixture(1)
        m.runtime.icons=IconDispatch.configured()
        original=m.runtime.api.call
        async def transport(method,**params):
            await original(method,**params)
            return {"message_id":80,"chat":{"id":params.get("chat_id")}}
        m.runtime.api.call=transport
        ident=m.create(99)["id"]
        m.content(99,ident,{"text":"Заголовок\n"+"Пример сообщения. "*70})
        await m.preview(99,ident)
        self.assertIsNone(m.stats(99,ident)["rate"])
        await m.confirm(99,ident,m.get(99,ident)["revision"])
        await m.step()
        for i,view,mid in [(1,"full",80),(1,"full",80),(2,"short",80),(3,"full",80),(4,"full",81),(5,"full",80)]:
            if i==5:errors.append(bot.ApiError(400,category="message_not_modified"))
            await m.handle(dict(callback_query=query(f"jbp:{ident}:{view}",1,mid,123,str(i))))
        stats=m.stats(99,ident)
        self.assertEqual([stats[k] for k in ("unique","expanded","repeat","collapsed","rate")],[1,2,1,1,100])
        self.assertTrue(any(method=="editMessageText" for method,_ in calls))


class Outbox(unittest.IsolatedAsyncioTestCase):
    asyncSetUp=fixtures.ConcurrentTest.asyncSetUp
    asyncTearDown=fixtures.ConcurrentTest.asyncTearDown
    key_for=fixtures.ConcurrentTest.key_for
    submit=fixtures.ConcurrentTest.submit
    until=fixtures.ConcurrentTest.until
    processed=fixtures.ConcurrentTest.processed
    drain=delivery.DeliveryTest.drain
    pending=delivery.DeliveryTest.pending

    async def test_delete_edit_and_one_replacement(self):
        original=self.api.call
        async def api(method,**params):
            await original(method,**params)
            return {"chat":{"id":11},"message_id":params.get("message_id",80)}
        self.api.call=api
        for i,text in enumerate(("/start","/help","/version"),1):
            if i==3:self.api.errors[11]=bot.ApiError(400,category="edit_unavailable")
            self.ident+=1
            self.submit(dict(update_id=self.ident,message=dict(message(text),message_id=i)))
            await self.processed()
            await self.until(lambda:len(self.api.sent)>=2*i,10)
            await self.drain(11)
        self.assertEqual([method for _,method,_ in self.api.sent],
                         ["sendMessage","deleteMessage","editMessageText","deleteMessage","sendMessage","deleteMessage"])

    async def test_announcement_after_screen_makes_next_screen_new_message_and_cleans_login(self):
        original=self.api.call
        receipts=[2]
        async def api(method,**params):
            result=await original(method,**params)
            if method=="sendMessage":
                value=receipts[0]
                receipts[0]+=1
                return {"chat":{"id":11},"message_id":value}
            if method=="editMessageText":
                return {"chat":{"id":11},"message_id":params["message_id"]}
            return result
        self.api.call=api
        self.submit({"update_id":1,"message":dict(message("/start"),message_id=1)})
        await self.processed(); await self.drain(11)
        await self.runtime.profile_work(11,lambda a:a.store.send("sendMessage",chat_id=11,text="Объявление"))
        await self.until(lambda:any(p.get("text")=="Объявление" for _,m,p in self.api.sent),10)
        await self.drain(11)
        stale=await self.runtime.profile_work(11,lambda a:ui.current(a.store,11,99))
        self.assertTrue(stale["stale"])
        self.submit({"update_id":2,"message":dict(message("/login"),message_id=4)})
        await self.processed(); await self.drain(11)
        state=await self.runtime.profile_work(11,lambda a:ui.current(a.store,11,99))
        self.assertFalse(state["stale"])
        self.assertNotEqual(state["message_id"],stale["message_id"])
        calls=[(m,p) for _,m,p in self.api.sent]
        self.assertFalse(any(m=="editMessageText" for m,_ in calls))
        self.assertTrue(any(m=="sendMessage" and "Story Insights" in p.get("text","") or m=="sendMessage" and "Недоступен" in p.get("text","") for m,p in calls))
        deleted=[p["message_id"] for m,p in calls if m=="deleteMessage"]
        self.assertIn(stale["message_id"],deleted)
        self.assertIn(4,deleted)

    async def test_real_routes(self):
        original=self.api.call
        async def receive(method,**params):
            result=await original(method,**params)
            if method in ("sendMessage","editMessageText"):
                return dict(chat={"id":11},message_id=params.get('message_id',301))
            return result
        self.api.call=receive
        async def enter(item):
            self.ident+=1
            if item.startswith('/'):
                msg=dict(fixtures.direct(self.ident,11,item)['message'],message_id=self.ident)
                self.submit(dict(update_id=self.ident,message=msg))
            else:
                self.submit(dict(update_id=self.ident,callback_query=query(item,mid=301,ident=str(self.ident))))
            await self.processed()
            await self.drain(11)
            return await self.runtime.profile_work(11,lambda a:ui.current(a.store,11,99))
        s=await enter('/start')
        result=[]
        for _,name in ui.ROOT:
            data=next(x for x in s['buttons'] if x.endswith(':'+name))
            s=await enter(data)
            result.append((name,s['section'],s['revision'],s['message_id']))
            self.assertEqual(s['section'],name)
            self.assertEqual(s['message_id'],301)
            home=next(x for x in s['buttons'] if x.startswith('jx:') and x.endswith(':start'))
            s=await enter(home)
            self.assertEqual(s['section'],'start')
        verbs=[m for _,m,_ in self.api.sent]
        counts={k:verbs.count(k) for k in set(verbs)}
        self.assertEqual(len(result),10)
        self.assertEqual(counts["sendMessage"],1)
        self.assertEqual(counts["editMessageText"],20)
        self.assertEqual(counts["answerCallbackQuery"],20)
        self.assertEqual(counts["deleteMessage"],1)
