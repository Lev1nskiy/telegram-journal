"""Регрессия расписания, доступа, смешанных страниц и допуска."""
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock
from datetime import datetime, timezone
from types import SimpleNamespace as N
from story_bridge import Vault
from story_schedule import interval, retry
from story_service import read_views
from tools.story_insights import Incomplete
try:
    from telethon import types as t
    from ops.story_login import activate
except ImportError:
    t = None


@unittest.skipUnless(t, "Нужны зависимости Story")
class Pages(unittest.IsolatedAsyncioTestCase):
    async def test_mixed(self):
        stamp = datetime.now(timezone.utc)
        page = N(count=3, users=[t.User(1)], views=[
            t.StoryView(1, stamp), t.StoryViewPublicForward(N(peer_id=t.PeerChannel(2), id=4))],
            next_offset="second")
        last = N(count=3, users=[], views=[
            t.StoryViewPublicRepost(t.PeerUser(3), N(id=5))], next_offset=None)
        rpc = AsyncMock(side_effect=[page, last])
        self.assertEqual(list(await read_views(rpc, lambda: True)), [1])
        self.assertEqual([x.args[0] for x in rpc.await_args_list], ["","second"])

    async def test_deleted_card_does_not_discard_other_users(self):
        stamp = datetime.now(timezone.utc)
        meta = {}
        page=N(count=3, users=[t.User(1),t.User(2,deleted=True)],
               views=[t.StoryView(i,stamp) for i in (1,2,3)],next_offset=None)
        rows=await read_views(AsyncMock(return_value=page),lambda:True,meta)
        self.assertEqual(list(rows),[1])
        self.assertEqual(meta,{"unavailable":2})

    async def test_incomplete(self):
        stamp = datetime.now(timezone.utc)
        def page(count, uid, offset):
            return N(count=count, users=[t.User(uid)], views=[t.StoryView(uid, stamp)], next_offset=offset)
        for pages in ([page(2,1,None)], [page(2,1,"a"), page(2,1,None)],
                      [page(3,1,"a"), page(3,2,"a")], [page(2,1,"a"), page(3,2,None)]):
            with self.assertRaises(Incomplete):
                await read_views(AsyncMock(side_effect=pages),lambda:True)

    async def test_private_activation(self):
        v=Vault(":memory:",b"a"*32,22)
        self.addCleanup(v.db.close)
        v.authorize(77,personal=True)
        with self.assertRaises(PermissionError):activate(v,78,"test")
        activate(v,77,"test")
        self.assertEqual(v.get(77)["mode"],"watch")
        with self.assertRaises(PermissionError):activate(v,77,"test")
        v.authorize(77,revoke=True)
        with self.assertRaises(PermissionError):activate(v,77,"test")
        v.put(dict(owner=78,mode="personal",until=time.time()-1))
        with self.assertRaises(PermissionError):activate(v,78,"test")


    async def test_time_budget_no_starvation(self):
        from datetime import timedelta
        from unittest.mock import patch
        from story_service import inspect_stories
        from telethon import functions
        at=datetime.now(timezone.utc)
        now=[0]
        seen=[]
        state=dict(owner=31,premium=True)
        async def rpc(req):
            if isinstance(req,functions.stories.GetPeerStoriesRequest):
                return N(stories=N(peer=t.PeerUser(31),stories=[]))
            if isinstance(req,functions.stories.GetStoryViewsListRequest):
                now[0]+=10
                seen.append(req.id)
                return N(count=0,users=[],views=[],next_offset=None)
            ids=[i for i in range(25,0,-1) if not req.offset_id or i<req.offset_id][:9]
            return N(count=25,stories=[t.StoryItem(i,at,at+timedelta(days=1),None,out=True,
                        views=N(has_viewers=True)) for i in ids],pinned_to_top=[])
        with patch("story_service.time",N(time=time.time,monotonic=lambda:now[0])):
            for _ in range(20):
                self.assertEqual(await inspect_stories(rpc,state,lambda:True),[])
                if not state["pending"]:break
        self.assertFalse(state["pending"])
        self.assertEqual(sorted(seen),list(range(1,26)))
        self.assertFalse(state["pause"])

    async def test_fast_catalog_and_archive_interval(self):
        from story_service import inspect_stories
        from story_schedule import ARCHIVE_PAUSE
        from telethon import functions
        from datetime import datetime, timezone, timedelta
        now=time.time()
        data=dict(owner=31,premium=True,last=int(now),snapshots={
            "9":{"at":int(now)-10,"expiry":int(now)+300,
                 "boundary":[int(now)-1000,"archive",True,False],"seen":[],"missing":[]}})
        active=[None]
        events=[]
        async def rpc(req):
            if isinstance(req,functions.stories.GetPeerStoriesRequest):
                events.append("peer")
                return N(stories=N(peer=t.PeerUser(31),stories=[active[0]] if active[0] else []))
            if isinstance(req,functions.stories.GetPinnedStoriesRequest):
                events.append("pinned")
                return N(count=0,stories=[],pinned_to_top=[])
            if isinstance(req,functions.stories.GetStoriesArchiveRequest):
                events.append("archive")
                return N(count=0,stories=[],pinned_to_top=[])
            events.append("views")
            return N(count=0,views=[],users=[],next_offset=None)
        self.assertEqual(await inspect_stories(rpc,data,lambda:True),[])
        self.assertEqual(events,["peer"])
        self.assertIn("9",data["snapshots"])
        self.assertEqual(data["active"],0)
        events.clear()
        stamp=datetime.now(timezone.utc)
        active[0]=t.StoryItem(5,stamp-timedelta(minutes=5),stamp+timedelta(hours=23),
                              None,out=True,views=None)
        self.assertEqual(await inspect_stories(rpc,data,lambda:True),[])
        self.assertEqual(events,["peer","views"])
        self.assertIn("5",data["snapshots"])
        self.assertIn("9",data["snapshots"])
        self.assertEqual(data["active"],1)
        events.clear()
        active[0]=None
        data["last"]=int(time.time())-ARCHIVE_PAUSE-1
        self.assertEqual(await inspect_stories(rpc,data,lambda:True),[])
        self.assertEqual(events,["peer","pinned","archive"])
        self.assertNotIn("9",data["snapshots"])
        self.assertGreaterEqual(data["last"],int(now))

    async def test_partial_cannot_confirm_disappearance(self):
        from datetime import timedelta
        from story_service import inspect_stories
        from telethon import functions
        state=dict(owner=31)
        at=datetime.now(timezone.utc)
        async def rpc(req):
            if isinstance(req,functions.stories.GetPeerStoriesRequest):
                return N(stories=N(peer=t.PeerUser(31),stories=[
                    t.StoryItem(1,at,at+timedelta(days=1),None,out=True)]))
            return N(count=int(mode!="empty"),users=[t.User(1)],next_offset=None,
                     views=[t.StoryView(1,at)] if mode=="full" else [])
        for mode in ["full","empty","broken","empty","empty","full","empty"]:
            self.assertFalse(await inspect_stories(rpc,state,lambda:True))
        self.assertEqual(len(await inspect_stories(rpc,state,lambda:True)),1)
        self.assertFalse(await inspect_stories(rpc,state,lambda:True))


class Schedule(unittest.TestCase):
    def test_cost(self):
        d=dict(active=1,calls=5)
        self.assertLess(interval(d,1,0,0),180)
        self.assertLessEqual(interval(dict(d,event=True),1,0,0),interval(d,1,0,0))
        self.assertGreater(interval(d,50,0,0),interval(d,1,0,0))
        self.assertGreater(retry(1,540),540)
        self.assertGreater(retry(4),retry(1))
    def test_minimal_active_pause(self):
        for flags in (dict(active=1),dict(active=1,event=True),
                      dict(active=1,pending=True),dict(active=1,quiet=3)):
            self.assertEqual(interval(dict(calls=1,**flags),1,0,0),1)
        self.assertEqual(interval(dict(active=1,calls=5,quiet=3),1,0,0),4)
        self.assertEqual(interval(dict(calls=1,quiet=3),1,0,0),5)

    def test_policy(self):
        root = Path(__file__).resolve().parents[1]
        cases = [
            ("ops/install_255.sh",
             ["regression", "memory", "manifest", "lifecycle", "story_live"],
             ["digest_quality", "emoji_clients", "voice_quality"]),
            ("ops/install_2551.sh",
             ["regression", "memory", "manifest", "lifecycle", "security", "qr_login", "qr_login_2fa",
              "account_isolation", "qr_expiration", "authorization_cancellation",
              "authorization_revocation", "restart_recovery", "story_live", "story_delivery",
              "emoji_clients", "backup", "restore", "migration", "rollback", "reinstall"],
             ["digest_quality", "voice_quality"]),
        ]
        for name, mandatory, optional in cases:
            src = (root / name).read_text()
            block = src[src.index("mandatory="):src.index("source=base/")]

            def validate(override, approval, mandatory=mandatory, optional=optional, block=block, name=name):
                checks = dict.fromkeys(mandatory, "PASS")
                checks.update(dict.fromkeys(optional, "NOT_VERIFIED"))
                checks.update(override)
                exec(block, dict(e=dict(checks=checks, deferred_noncritical=optional,
                                        story_scope="qr_no_2fa_only"),
                                 p=dict(deferred_noncritical=approval, story_scope="qr_no_2fa_only"),
                                 sys=__import__("sys")))
            validate({}, optional)
            failures = [({}, []), ({"story_live": "PARTIAL"}, optional),
                        ({"voice_quality": "FAIL"}, optional), ({"security": "FAIL"}, optional)]
            if name.endswith("2551.sh"):
                failures += [({"qr_login_2fa": "NOT_VERIFIED"}, optional),
                             ({"emoji_clients": "NOT_VERIFIED"}, optional),
                             ({"story_delivery": "FAIL"}, optional)]
            for changes, decision in failures:
                with self.assertRaises(SystemExit):
                    validate(changes, decision)
