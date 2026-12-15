"""Серверный режим. Внешние вызовы заменены, работа профилей и БД реальная."""
import asyncio
from datetime import datetime, timezone
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, Mock, patch

from qa import test_native_access as native
from qa.test_concurrency import direct
from story_bridge import Vault
from story_service import Service, compare, inspect_stories, queue
from tools.story_insights import Viewer, Incomplete

try:
    from telethon import types, functions, errors
    import segno
except ImportError:
    types = None


def prepare(test):
    tmp = tempfile.TemporaryDirectory()
    test.addCleanup(tmp.cleanup)
    test.path = Path(tmp.name)/"profiles.sqlite"
    test.vault = Vault(test.path,b"k"*32,99)
    test.addCleanup(test.vault.db.close)
    test.f = native.NativeAccessTest()
    test.f.setUp()
    test.addCleanup(test.f.doCleanups)
    test.f.store.stories = test.vault
    test.f.texts()


def connected(vault, owner=11):
    vault.authorize(owner)
    data = vault.get(owner)
    data.update(mode="watch",session="synthetic-key",snapshots={})
    vault.commit(data)
    return data


class Control(unittest.TestCase):
    def setUp(self):
        prepare(self)

    def test_default_and_no_module_opt_in(self):
        self.f.command("/start")
        self.assertIn("/login",self.f.texts())
        self.f.command("/login")
        self.assertIn("широкими правами", self.f.texts())
        self.assertEqual(self.vault.get(11)["mode"],"qr")

    def test_private(self):
        for extra in ({"forward_origin":{"type":"user"}},{"via_bot":{"id":8}},
                      {"chat":{"id":11,"type":"supergroup"}}):
            msg = direct(100,11,"/login")
            msg["message"].update(extra)
            self.f.handle(msg)
        self.f.handle(direct(101,12,"/login"))
        self.f.command("/story_event fake")
        self.assertIsNone(self.vault.get(11))
        self.assertFalse(self.f.jobs())

    def test_revoke_race(self):
        data = connected(self.vault)
        self.f.command("/stories_off")
        self.assertFalse(self.vault.commit(data))
        self.assertEqual(self.vault.get(11)["mode"],"revoke")
        self.f.texts()
        queue(self.f.account,self.vault,data,[],"stale")
        self.assertFalse(self.f.jobs())

    def test_restart_authentication_and_isolation(self):
        data = connected(self.vault)
        other = connected(self.vault,33)
        self.assertNotIn(b"synthetic-key",self.path.read_bytes())
        reopened = Vault(self.path,b"k"*32,99)
        self.addCleanup(reopened.db.close)
        self.assertEqual(reopened.get(11),data)
        self.assertEqual(len(reopened.due(set(),1)),1)
        with reopened.db:
            reopened.db.execute("UPDATE profiles SET data=(SELECT data FROM profiles WHERE k=?) WHERE k=?",
                                (reopened.index(11),reopened.index(33)))
        from cryptography.exceptions import InvalidTag
        with self.assertRaises(InvalidTag):
            reopened.get(33)
        self.assertEqual(reopened.due(set(),2),[data])

    def test_cap(self):
        connected(self.vault)
        with patch("story_bridge.shutil.disk_usage",return_value=NS(free=0)):
            self.vault.authorize(22)
            self.assertIsNone(self.vault.get(22))
            self.assertEqual(self.vault.get(11)["mode"],"watch")

    def test_queue_dedup_and_foreign(self):
        data = connected(self.vault)
        other = connected(self.vault,33)
        now = int(time.time())
        notes = [("7",[52,"Оля\n@spam","olya",now-200],now+400,now)]
        with self.assertRaises(ValueError):
            queue(self.f.account,self.vault,other,notes,None)
        for _ in range(2):
            queue(self.f.account,self.vault,data,notes,None)
        [(method, payload)] = self.f.jobs()
        self.assertEqual((method, payload["chat_id"]),("sendMessage",11))
        self.assertTrue(payload["protect_content"])
        self.assertNotIn("@spam",payload["text"])
        for field in ("Оля","ID 52","t.me/olya","UTC","Причина неизвестна"):
            self.assertIn(field,payload["text"])

    def test_two_full_lists(self):
        first,_ = compare(None,{21:Viewer(21,"А","",None)},100,1000)
        second,notes = compare(first,{},200,1000)
        self.assertFalse(notes)
        self.assertEqual(len(compare(second,{},300,1000)[1]),1)
        self.assertFalse(compare(second,{},800,1000)[1])
        self.assertFalse(compare(second,{},300,1100)[1])


@unittest.skipUnless(types,"Серверные зависимости")
class Worker(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        prepare(self)
        async def profile(owner, op, *args):
            return op(self.f.account,*args)
        self.api = AsyncMock(return_value={"message_id":19})
        self.worker = Service(NS(profile_work=profile, api=NS(call=self.api)),self.vault,1,"fake")
        self.me = NS(id=11,bot=False)
        self.client = AsyncMock()
        self.client.get_me.return_value = self.me
        self.client.session = NS(save=lambda:"synthetic-key")
        self.client.qr_login.return_value = NS(url="tg://login?token=synthetic",wait=AsyncMock(return_value=self.me))
        self.worker.client = lambda _:self.client

    async def test_login_immediately_watches(self):
        self.f.command("/login")
        await self.worker.process(self.vault.get(11))
        data = self.vault.get(11)
        self.assertEqual(data["mode"],"watch")
        self.assertEqual(self.vault.due(set(),1),[data])
        self.assertEqual([x.args[0] for x in self.api.await_args_list],["sendPhoto","deleteMessage"])
        self.assertTrue(self.api.await_args_list[0].kwargs["protect_content"])
        self.assertNotIn("synthetic-key",self.f.texts())
        with patch("story_service.inspect_stories", AsyncMock(return_value=[])) as scan:
            await self.worker.process(data)
            scan.assert_awaited_once()
        self.client.qr_login.assert_awaited_once()

    async def test_wrong_owner(self):
        self.f.command("/login")
        self.me.id = 33
        await self.worker.process(self.vault.get(11))
        self.client.log_out.assert_awaited_once()
        self.assertIsNone(self.vault.get(11))

    async def test_2fa_no_collection(self):
        self.f.command("/login")
        self.client.qr_login.return_value.wait.side_effect = errors.SessionPasswordNeededError(None)
        await self.worker.process(self.vault.get(11))
        self.assertIsNone(self.vault.get(11))
        joined = " ".join(self.f.texts())
        self.assertIn("двухэтапной проверкой", joined)
        self.assertIn("Не отправляйте пароль", joined)
        self.assertNotIn("терминал", joined.lower())
        self.assertNotIn("защищённую ссылку", joined.lower())
        self.f.command("/login_2fa")
        self.assertIn("Команда отключена", " ".join(self.f.texts()))
        self.assertIsNone(self.vault.get(11))

    async def test_revoke(self):
        connected(self.vault)
        self.f.command("/stories_off")
        await self.worker.process(self.vault.get(11))
        self.assertIsNone(self.vault.get(11))
        self.client.log_out.assert_awaited_once()

    async def test_no_relogin_on_network_failure(self):
        data = connected(self.vault)
        self.client.connect.side_effect = OSError
        await self.worker.process(data)
        self.assertEqual(self.vault.get(11)["mode"],"watch")
        self.assertEqual(self.vault.due(set(),1),[])
        self.client.qr_login.assert_not_awaited()

    async def test_recover_authorization_after_interrupt(self):
        self.vault.authorize(11)
        pending = self.vault.get(11)
        pending.update(session="synthetic-key",until=0)
        self.vault.commit(pending)
        await self.worker.process(self.vault.get(11))
        self.client.qr_login.assert_not_awaited()
        self.assertEqual(self.vault.get(11)["mode"],"watch")

    async def test_revoked_externally(self):
        data = connected(self.vault)
        self.client.get_me.return_value = None
        await self.worker.process(data)
        self.assertIsNone(self.vault.get(11))
        self.client.qr_login.assert_not_awaited()

    async def test_scheduler_limit_and_resume(self):
        for owner in range(11,17):
            connected(self.vault,owner)
        self.worker.process = AsyncMock(side_effect=lambda data: None)
        task = asyncio.create_task(self.worker.loop())
        try:
            await asyncio.sleep(.05)
            self.assertEqual(self.worker.process.await_count,2)
            self.assertTrue(self.worker.health()["running"])
        finally:
            task.cancel()
            await asyncio.gather(task,return_exceptions=True)
            await self.worker.stop()

    async def test_flood(self):
        data = connected(self.vault)
        self.client.get_me.side_effect = errors.FloodWaitError(None,capture=540)
        await self.worker.process(data)
        due = self.vault.db.execute("SELECT due FROM profiles").fetchone()[0]
        self.assertGreater(due,time.time()+530)

    async def test_own_active_only(self):
        data = connected(self.vault)
        def dt(offset):
            return datetime.fromtimestamp(time.time()+offset,timezone.utc)
        async def call(req):
            self.assertIsInstance(req.peer,types.InputPeerSelf)
            if isinstance(req, functions.stories.GetPeerStoriesRequest):
                items = [types.StoryItem(i,dt(-100),dt(t),None,out=o)
                         for i,t,o in ((1,900,True),(2,900,True),(3,-1,True),(4,900,False))]
                return NS(stories=NS(peer=types.PeerUser(11),stories=items))
            self.assertIn(req.id,(1,2))
            return types.stories.StoryViewsList(1,1,0,0,[types.StoryView(15,dt(-5))],[],
                                                [types.User(15,first_name="Максим")])
        self.assertEqual(await inspect_stories(call,data,lambda:True),[])
        self.assertEqual(set(data["snapshots"]),{"1","2"})
        with self.assertRaises(Incomplete):
            await inspect_stories(call,data,lambda:False)


class RuntimePath(unittest.IsolatedAsyncioTestCase):
    async def test_real_queue_two_owners(self):
        async def case(runtime, api, ingest):
            vault = Vault(":memory:",b"k"*32,99)
            self.addCleanup(vault.db.close)
            runtime.story = Service(runtime,vault,1,"fake")
            await ingest([direct(101,11,"/start"),direct(102,33,"/start")])
            await ingest([direct(103,11,"/login"),direct(104,33,"/login")])
            self.assertNotEqual(vault.get(11)["epoch"],vault.get(33)["epoch"])
            data = connected(vault)
            now = int(time.time())
            await runtime.profile_work(11,queue,vault,data,[("13",[43,"Андрей","",now-260],now+300,now)],None)
            for _ in range(250):
                if any("ID 43" in p.get("text","") for _,_,p in api.sent):
                    break
                await asyncio.sleep(.02)
            found = [p for _,_,p in api.sent if "ID 43" in p.get("text","")]
            self.assertEqual([p["chat_id"] for p in found],[11])
            self.assertNotIn("_story_epoch",found[0])
            self.assertEqual(runtime.metrics.counts["handler_errors"],0)
        await native.NativeRuntimeTest().run_case(case)
