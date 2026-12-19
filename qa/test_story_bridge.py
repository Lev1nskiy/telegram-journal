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
from story_bridge import LOGIN_PROMPT, TWO_FA_MESSAGE, WARNING, Vault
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
    vault.remove(owner)
    vault.revoke_consent(owner)
    vault.record_consent(owner)
    vault.authorize(owner)
    data = vault.get(owner)
    data.update(mode="watch",session="synthetic-key",snapshots={})
    vault.commit(data)
    return data


def pending_qr(vault, owner=11):
    ok, token, _ = vault.offer_login(owner)
    assert ok
    vault.record_consent(owner)
    assert vault.confirm_login(owner, token) == "started"
    return vault.get(owner)


def callback_update(owner, data, query_id="cb-1", message=None):
    message = message or {
        "message_id": 50, "chat": {"id": owner, "type": "private"},
        "from": {"id": 99, "is_bot": True}, "text": "warning",
    }
    return {
        "update_id": 500,
        "callback_query": {
            "id": query_id, "from": {"id": owner}, "message": message, "data": data,
        },
    }


class Control(unittest.TestCase):
    def setUp(self):
        prepare(self)

    def test_default_and_no_module_opt_in(self):
        self.f.command("/start")
        self.assertIn("/login",self.f.texts())
        self.f.command("/login")
        payloads = self.f.jobs()
        self.assertEqual(len(payloads), 1)
        method, payload = payloads[0]
        self.assertEqual(method, "sendMessage")
        self.assertEqual(payload["text"], LOGIN_PROMPT)
        rows = payload["reply_markup"]["inline_keyboard"]
        state = self.vault.get(11)
        self.assertEqual(state["mode"], "confirm")
        self.assertEqual([b["text"] for row in rows for b in row],
                         ["Политика конфиденциальности", "Согласие на обработку данных",
                          "Даю согласие", "Отмена"])
        self.assertEqual(rows[0][0]["callback_data"], f"sl:{state['offer']}:policy")
        self.assertEqual(rows[1][0]["callback_data"], f"sl:{state['offer']}:consent_doc")
        self.assertEqual(rows[2][0]["callback_data"], f"sl:{state['offer']}:connect")
        self.assertEqual(rows[2][1]["callback_data"], f"sl:{state['offer']}:cancel")
        self.assertFalse(self.vault.has_valid_consent(11))
        self.f.texts()

    def test_warning_confirm_and_cancel_callbacks_are_owner_bound(self):
        self.f.command("/login")
        self.f.texts()
        state = self.vault.get(11)
        connect = f"sl:{state['offer']}:connect"
        cancel = f"sl:{state['offer']}:cancel"
        self.f.handle(callback_update(11, connect))
        self.assertEqual(self.vault.get(11)["mode"], "qr")
        self.assertTrue(self.vault.has_valid_consent(11))
        jobs = self.f.jobs()
        self.assertIn("answerCallbackQuery", [method for method, _ in jobs])
        self.assertIn("editMessageText", [method for method, _ in jobs])
        self.assertNotIn("sendPhoto", [method for method, _ in jobs])
        # Replay cannot create a second auth request or change epoch.
        qr_state = self.vault.get(11)
        self.f.handle(callback_update(11, connect, query_id="cb-2"))
        self.assertEqual(self.vault.get(11)["epoch"], qr_state["epoch"])
        self.assertIn("answerCallbackQuery", [m for m, _ in self.f.jobs()])
        # Forged/foreign callbacks do not touch state.
        self.f.handle(callback_update(11, f"sl:{'0'*12}:cancel"))
        self.assertEqual(self.vault.get(11)["epoch"], qr_state["epoch"])
        self.f.handle(callback_update(33, cancel, query_id="cb-3"))
        self.assertEqual(self.vault.get(11)["epoch"], qr_state["epoch"])
        # Cancel from the QR message removes the pending request.
        photo_message = {
            "message_id": 51, "chat": {"id": 11, "type": "private"},
            "from": {"id": 99, "is_bot": True}, "photo": [{"file_id": "qr"}],
            "caption": "QR",
        }
        self.f.handle(callback_update(11, cancel, query_id="cb-4", message=photo_message))
        self.assertIsNone(self.vault.get(11))
        self.assertIn("Подключение отменено", self.f.texts())
        self.assertIsNone(self.vault.get(11))

    def test_cancel_before_confirm_and_retry_offer(self):
        self.f.command("/login")
        state = self.vault.get(11)
        old = state["offer"]
        self.f.handle(callback_update(11, f"sl:{old}:cancel", query_id="cb-1"))
        self.assertIsNone(self.vault.get(11))
        self.assertIn("Подключение отменено", self.f.texts())
        self.f.command("/login")
        state = self.vault.get(11)
        self.assertEqual(state["mode"], "confirm")
        # New /login replaces the offer; the old button is stale.
        self.f.command("/login")
        fresh = self.vault.get(11)
        self.assertNotEqual(fresh["offer"], state["offer"])
        self.f.handle(callback_update(11, f"sl:{state['offer']}:connect", query_id="cb-2"))
        self.assertEqual(self.vault.get(11)["mode"], "confirm")
        self.assertIn("устарел", self.f.texts())
        self.f.handle(callback_update(11, f"sl:{fresh['offer']}:connect", query_id="cb-3"))
        self.assertEqual(self.vault.get(11)["mode"], "qr")

    def test_expired_offer_and_qr_are_cleaned(self):
        self.f.command("/login")
        state = self.vault.get(11)
        state["until"] = time.time() - 1
        self.vault.put(state)
        self.f.handle(callback_update(11, f"sl:{state['offer']}:connect", query_id="cb-1"))
        self.assertIsNone(self.vault.get(11))
        self.assertIn("истёк", self.f.texts())
        pending_qr(self.vault, 11)
        data = self.vault.get(11)
        data["until"] = time.time() - 1
        self.vault.commit(data)
        self.assertEqual(self.vault.cancel_login(11, data["offer"]), "expired")
        self.assertIsNone(self.vault.get(11))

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

    def test_stories_card_revoke_button_is_owner_bound(self):
        data = connected(self.vault)
        self.f.command("/stories")
        [(_, card)] = self.f.jobs()
        button = card["reply_markup"]["inline_keyboard"][0][0]
        self.assertEqual(button["callback_data"], f"sl:{data['offer']}:revoke")
        self.f.handle(callback_update(11, button["callback_data"], query_id="cb-r1"))
        self.assertEqual(self.vault.get(11)["mode"], "revoke")
        self.assertEqual(self.vault.get(11)["epoch"] != data["epoch"], True)
        self.assertIn("Отключение запущено", self.f.texts())
        self.assertEqual(self.vault.consent_state(11)[0], "revoked")
        # Repeated/stale token cannot start a second revocation and never touches other owners.
        state = self.vault.get(11)
        self.f.handle(callback_update(11, button["callback_data"], query_id="cb-r2"))
        self.assertEqual(self.vault.get(11)["epoch"], state["epoch"])
        other = connected(self.vault, 33)
        self.f.handle(callback_update(33, f"sl:{other['offer']}:revoke", query_id="cb-r3"))
        self.assertEqual(self.vault.get(33)["mode"], "watch")
        self.f.handle(callback_update(11, f"sl:{other['offer']}:cancel", query_id="cb-r4"))
        self.assertEqual(self.vault.get(33)["mode"], "watch")
        self.assertEqual(self.vault.get(11)["mode"], "revoke")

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
        self.assertIn("Просмотр исчез", payload["text"])
        for field in ("Оля", "ID 52", "@olya", "t.me/olya", "Просмотр:", "Обнаружено:"):
            self.assertIn(field, payload["text"])
        self.assertNotIn("двух полных списках", payload["text"])
        self.assertNotIn("Причина неизвестна", payload["text"])
        self.assertEqual(payload["parse_mode"], "HTML")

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
        pending_qr(self.vault, 11)
        await self.worker.process(self.vault.get(11))
        data = self.vault.get(11)
        self.assertEqual(data["mode"],"watch")
        self.assertEqual(self.vault.due(set(),1),[data])
        self.assertEqual([x.args[0] for x in self.api.await_args_list],["sendPhoto","deleteMessage"])
        photo = self.api.await_args_list[0].kwargs
        self.assertTrue(photo["protect_content"])
        self.assertIn("Отсканируйте QR-код", photo["caption"])
        cancel = photo["reply_markup"]["inline_keyboard"][0][0]
        self.assertEqual(cancel["callback_data"], f"sl:{data['offer']}:cancel")
        self.assertIn("Story Insights подключён", self.f.texts())
        self.assertNotIn("synthetic-key", self.f.texts())
        with patch("story_service.inspect_stories", AsyncMock(return_value=[])) as scan:
            await self.worker.process(data)
            scan.assert_awaited_once()
        self.client.qr_login.assert_awaited_once()

    async def test_wrong_owner(self):
        pending_qr(self.vault, 11)
        self.me.id = 33
        await self.worker.process(self.vault.get(11))
        self.client.log_out.assert_awaited_once()
        self.assertIsNone(self.vault.get(11))

    async def test_2fa_no_collection(self):
        pending_qr(self.vault, 11)
        self.client.qr_login.return_value.wait.side_effect = errors.SessionPasswordNeededError(None)
        await self.worker.process(self.vault.get(11))
        self.assertIsNone(self.vault.get(11))
        joined = self.f.texts()
        self.assertIn(TWO_FA_MESSAGE, joined)
        self.assertIn("двухфакторной аутентификацией", joined)
        self.assertIn("Настройки безопасности не изменены", joined)
        self.assertNotIn("терминал", joined.lower())
        self.assertNotIn("защищённую ссылку", joined.lower())
        self.assertNotIn("отключ", joined.lower())
        self.assertNotIn("код", joined.lower().replace("подключение", ""))
        self.client.log_out.assert_awaited()
        self.f.command("/login_2fa")
        self.assertIn("Команда отключена", self.f.texts())
        self.assertIsNone(self.vault.get(11))
        # After a safe refusal the user can retry from the warning card.
        self.f.command("/login")
        self.assertEqual(self.vault.get(11)["mode"], "confirm")

    async def test_qr_cancel_cleans_state_without_activation(self):
        data = pending_qr(self.vault, 11)
        self.assertEqual(self.vault.cancel_login(11, data["offer"]), "cancelled")
        self.assertIsNone(self.vault.get(11))
        await self.worker.process(data)
        self.client.qr_login.assert_not_awaited()
        self.assertIsNone(self.vault.get(11))
        self.assertNotIn("watch", str(self.vault.due(set(), 2)))

    async def test_qr_expiration_is_reported_and_cleaned(self):
        data = pending_qr(self.vault, 11)
        data["until"] = time.time() - 1
        self.vault.commit(data)
        await self.worker.process(data)
        self.assertIsNone(self.vault.get(11))
        self.assertIn("QR-код устарел", self.f.texts())
        self.client.qr_login.assert_not_awaited()

    async def test_expired_qr_refreshes_once_and_can_still_succeed(self):
        pending_qr(self.vault, 11)
        self.client.qr_login.return_value.wait.side_effect = [asyncio.TimeoutError(), self.me]
        await self.worker.process(self.vault.get(11))
        self.assertEqual(self.vault.get(11)["mode"], "watch")
        self.client.qr_login.assert_awaited()
        self.assertEqual(self.client.qr_login.await_count, 2)
        methods = [x.args[0] for x in self.api.await_args_list]
        self.assertEqual(methods.count("sendPhoto"), 2)
        self.assertEqual(methods.count("deleteMessage"), 2)

    async def test_2fa_during_qr_refresh_is_still_refused(self):
        pending_qr(self.vault, 11)
        qr = self.client.qr_login.return_value
        qr.wait.side_effect = errors.SessionPasswordNeededError(None)
        await self.worker.process(self.vault.get(11))
        self.assertIsNone(self.vault.get(11))
        self.assertIsNone(self.vault.due(set(), 2) or None)
        self.client.log_out.assert_awaited()

    async def test_watch_revoked_session_stops_without_relogin(self):
        data = connected(self.vault, 11)
        self.client.get_me.side_effect = errors.AuthKeyDuplicatedError(None)
        await self.worker.process(data)
        self.assertIsNone(self.vault.get(11))
        self.client.qr_login.assert_not_awaited()
        joined = self.f.texts()
        self.assertIn("Сеанс Telegram завершён", joined)
        self.assertIn("/login", joined)
        self.assertIn("Story Insights отключён", joined)
        self.assertEqual(self.vault.consent_state(11)[0], "revoked")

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
        pending_qr(self.vault, 11)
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
    async def test_runtime_login_warning_card_uses_custom_emoji_buttons(self):
        async def case(runtime, api, ingest):
            vault = Vault(":memory:", b"k" * 32, 99)
            self.addCleanup(vault.db.close)
            runtime.story = Service(runtime, vault, 1, "fake")
            await ingest([direct(101, 11, "/start"), direct(102, 11, "/login")])
            warning = None
            for _ in range(400):
                warning = next((p for _, m, p in api.sent
                                if m in ("sendMessage","editMessageText") and "reply_markup" in p
                                and "Story Insights" in p.get("text", "")
                                and any(b["callback_data"].startswith("sl:") for row in p["reply_markup"]["inline_keyboard"] for b in row)), None)
                if warning:
                    break
                await asyncio.sleep(.01)
            self.assertIsNotNone(warning)
            self.assertIn("<tg-emoji", warning["text"])
            self.assertIn("Отслеживание изменений просмотров", warning["text"])
            rows = warning["reply_markup"]["inline_keyboard"]
            self.assertEqual([b["callback_data"].split(":")[-1] for b in rows[-1]], ["back","start"])
            rows=rows[:-1]
            labels = [b["text"] for row in rows for b in row]
            self.assertEqual(labels, ["Политика конфиденциальности", "Согласие на обработку данных",
                                       "Даю согласие", "Отмена"])
            self.assertTrue(all(b["callback_data"].startswith("sl:") for row in rows for b in row))
            self.assertEqual(vault.get(11)["mode"], "confirm")
            self.assertFalse(vault.has_valid_consent(11))
            self.assertEqual(runtime.metrics.counts["handler_errors"], 0)
        await native.NativeRuntimeTest().run_case(case)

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
