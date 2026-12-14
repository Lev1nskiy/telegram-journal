"""Проверка цепочки от клиента до очереди личного профиля."""
from datetime import datetime, timezone
from types import SimpleNamespace as NS
from unittest import TestCase, IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch
import time
import asyncio
import unittest

from qa import test_native_access as native
from qa.test_concurrency import direct
import story_bridge as bridge
from tools.story_insights import Viewer, Incomplete

try:
    import story_client as client
except ModuleNotFoundError as e:
    if e.name != "telethon":
        raise
    client = None


def setup(test):
    f = native.NativeAccessTest()
    f.setUp()
    test.addCleanup(f.doCleanups)
    f.texts()
    f.command("/stories_on")
    reply = f.texts()
    test.assertIn("SI1 11 ", reply)
    return f, reply


class RuntimePath(IsolatedAsyncioTestCase):
    async def test_real_queue_two_owners(self):
        async def case(runtime, api, ingest):
            async def find(owner, term):
                for _ in range(300):
                    for _, method, payload in api.sent:
                        if method == "sendMessage" and payload.get("chat_id") == owner and term in payload["text"]:
                            return payload
                    await asyncio.sleep(.02)
                self.fail("Нет ответа " + term)
            await ingest([direct(101, 11, "/start"), direct(102, 33, "/start")])
            await ingest([direct(103, 11, "/stories_on"), direct(104, 33, "/stories_on")])
            key = (await find(11, "SI1 11 "))["text"].split()[-1]
            await find(33, "SI1 33 ")
            now = int(time.time())
            packet = bridge.seal(key, 11, [13, 43, "Андрей", "", now-260, now, now+300])
            await ingest([direct(105, 33, packet), direct(106, 11, packet), direct(107, 11, packet)])
            result = await find(11, "ID 43")
            self.assertTrue(result["protect_content"])
            self.assertEqual([p["chat_id"] for _, _, p in api.sent if "ID 43" in p.get("text", "")], [11])
            self.assertEqual(runtime.metrics.counts["handler_errors"], 0)
        await native.NativeRuntimeTest().run_case(case)


class Delivery(TestCase):
    def setUp(self):
        self.f, self.reply = setup(self)
        self.pub = self.reply.split()[-1]
        now = int(time.time())
        self.event = [33, 901, "<b>Оля\n@spam</b>", "olya", now-320, now, now+600]
        self.packet = bridge.seal(self.pub, 11, self.event)

    def test_isolation_and_replay(self):
        self.assertNotIn("Оля", self.packet)
        self.f.handle(direct(101, 12, self.packet))
        self.f.command(bridge.seal(self.pub, 12, self.event))
        self.assertEqual(self.f.jobs(), [])
        self.f.command(self.packet)
        self.f.command(bridge.seal(self.pub, 11, self.event))
        [(method, payload)] = self.f.jobs()
        self.assertEqual((method, payload["chat_id"]), ("sendMessage", 11))
        self.assertTrue(payload["protect_content"])
        self.assertNotIn("<", payload["text"])
        self.assertNotIn("@spam", payload["text"])
        for field in ("Оля", "https://t.me/olya", "ID 901", "№33", "UTC", "Причина неизвестна"):
            self.assertIn(field, payload["text"])

    def test_forward_group_invalid(self):
        for fields in ({"forward_origin": {"type": "user"}}, {"via_bot": {"id": 32}},
                       {"chat": {"type": "group", "id": 11}}):
            msg = direct(101, 11, self.packet)
            msg["message"].update(fields)
            self.f.handle(msg)
        for text in ("?", "A"*1800, "AAAA", self.packet[18:]):
            self.f.command(bridge.PREFIX + text)
        self.assertEqual([], self.f.jobs())

    def test_off_rekey(self):
        for cmd in ("/stories_on", "/stories_off"):
            self.f.command(cmd)
            self.f.texts()
            self.f.command(self.packet)
            self.assertEqual(self.f.jobs(), [])

    def test_bad_event(self):
        for i, v in ((0,-1), (1,True), (2,[]), (3,"@link"), (4,1), (5,1), (6,1)):
            data = self.event.copy()
            data[i] = v
            self.f.command(bridge.seal(self.pub, 11, data))
        self.assertFalse(self.f.jobs())

    def test_expired(self):
        with patch("time.time", return_value=time.time()+90000):
            self.assertIsNone(self.f.store.get(bridge.STATE, 11))

    def test_status(self):
        self.f.command(self.packet)
        self.f.texts()
        self.f.command("/stories")
        self.assertIn("Последнее событие", self.f.texts())


@unittest.skipUnless(client, "Нужны зависимости локального клиента")
class Client(IsolatedAsyncioTestCase):
    async def test_roundtrip(self):
        f, reply = setup(self)
        msg = NS(sender_id=7, out=False, fwd_from=None, via_bot_id=None, raw_text=reply)
        token = client.authorization([msg], 7, 11, time.time())
        self.assertIsNone(client.authorization([msg], 7, 12, time.time()))
        bot = NS(id=7)
        now = datetime.now(timezone.utc)
        record = {90: Viewer(90, "Иван", "", now)}
        item = NS(expire_date=datetime.fromtimestamp(time.time()+1000, timezone.utc))
        api = NS(is_connected=lambda: True, send_message=AsyncMock(),
                 get_messages=AsyncMock(return_value=[msg]))
        pages = [record, {}, Incomplete(), {}, {}, record, {}, {}, {}]
        with patch.object(client, "read", AsyncMock(side_effect=pages)), \
             patch.object(client, "active", AsyncMock(side_effect=[{25:item}]*len(pages)+[{}])):
            await client.follow(api, 11, bot, token, 25, sleep=AsyncMock())
        api.send_message.assert_awaited_once()
        f.command(api.send_message.await_args.args[1])
        self.assertIn("Иван", f.texts())

    async def test_api(self):
        t = client.types
        now = datetime.now(timezone.utc)
        page = t.stories.StoryViewsList(1,1,0,0,[t.StoryView(15,now)],[],[t.User(15,first_name="Максим")])
        api = AsyncMock(return_value=page)
        self.assertEqual((await client.read(api, 13))[15].name, "Максим")
        self.assertIsInstance(api.await_args.args[0].peer, t.InputPeerSelf)
        page.views = [NS(user_id=15)]
        with self.assertRaises(Incomplete):
            await client.read(api, 13)

    async def test_revocation(self):
        api = NS(is_connected=lambda: True, get_messages=AsyncMock(return_value=[]))
        with patch.object(client,"active",AsyncMock()) as fetch:
            await client.follow(api, 11, NS(id=7), ("bad",time.time()+100), 25)
            fetch.assert_not_awaited()
