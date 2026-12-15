"""Проверки на границах профиля, транспорта и диалога."""
import asyncio
from concurrent.futures import Future
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import httpx

from qa import test_native_access as native
from journal_transport import AsyncTelegram
from archive_media import MAX_FILE, MediaUnavailable
from journal_nlp import classify


class Dialog(unittest.TestCase):
    def setUp(self):
        self.f = native.NativeAccessTest()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.f.texts()

    def send(self, mid, text, author=9011, **fields):
        self.f.message(mid=mid,text=text,**{"from":{"id":author}},**fields)

    def tasks(self):
        return self.f.store.memory.rows(11,9011)

    def test_followup(self):
        self.send(1,"Когда появится время, проверь смету")
        self.assertEqual(len(self.tasks()),1)
        self.send(2,"Завтра в 15:00")
        self.assertEqual(self.tasks()[0]["status"],"SCHEDULED")
        self.send(3,"Смету я уже проверил",11)
        self.assertEqual(self.tasks()[0]["status"],"COMPLETED")

    def test_personal(self):
        self.send(1,"Мне поручили согласовать макет",11)
        self.assertEqual(self.tasks()[0]["assignee"],"owner")
        self.send(2,"Я почти согласовал макет",11)
        self.send(3,"Я еще не согласовал макет",11)
        self.send(4,"Я уже согласовал макет",9011)
        self.assertEqual(self.tasks()[0]["status"],"PENDING")
        self.send(5,"Я согласовал макет",11)
        self.assertEqual(self.tasks()[0]["status"],"COMPLETED")

    def test_topic_change(self):
        self.send(1,"Подпиши договор")
        self.send(2,"У нас сегодня прекрасная погода")
        self.send(3,"Готово",11)
        self.assertEqual(self.tasks()[0]["status"],"PENDING")

    def test_role_and_negation(self):
        for role,text in (("peer","Мне по работе нужно забрать пропуск"),("owner","Я бы хотел проверить счёт"),
                          ("peer","Если не сложно, передай соль"),("owner","Мне кент показывал оркестры и рои свои на прошке 500"),
                          ("peer","Если не сложно, он сам отправил письмо"),("owner","Мне поручили не подписывать акт")):
            self.assertNotIn(classify(text,role,mode="strict").decision,("create","suggest"),text)

    def test_first_message(self):
        for cmd in ("/start","/help","/connect"):
            self.f.command(cmd)
            first = self.f.jobs()[0][1]["text"]
            for term in ("/dialogs","/connect","/tasks","/files","/privacy","/help","15:00","недоступен"):
                self.assertIn(term,first)
            self.f.texts()

    def test_skip_denied_and_bound_reservation(self):
        for i in (1,2):
            self.f.message(mid=i,document=dict(file_id=str(i),file_size=800))
        archive=self.f.store.archive
        with patch.object(archive.access,"allowed",side_effect=[False,True]):
            self.assertEqual(archive.candidate(self.f.path.parent),(2,"2",800))
        self.assertGreater(self.f.store.db.execute("SELECT due FROM ja_versions WHERE id=1").fetchone()[0],time.time())

    def test_large_original_is_scoped(self):
        self.f.message(mid=1,document=dict(file_id="large",file_size=MAX_FILE+1))
        a=self.f.store.archive
        self.f.texts()
        self.assertFalse(a.request_original(22,1))
        self.assertTrue(a.request_original(11,1))
        self.assertEqual(self.f.jobs(),[["sendDocument",{"chat_id":11,"document":"large"}]])
        self.assertIsNone(a.open_media(1))
        with patch.object(a.access,"allowed",return_value=False):
            self.assertFalse(a.request_original(11,1))
        self.f.message(mid=2,document=dict(file_id="secret",file_size=MAX_FILE+1),has_protected_content=True)
        self.assertFalse(a.request_original(11,2))

    def test_partial_never_stored(self):
        self.f.message(mid=1,document=dict(file_id="x",file_size=800))
        a=self.f.store.archive
        result=Future()
        result.set_result((b"bad","pdf"))
        for _ in range(5):
            a.finish_fetch(1,result,int(time.time()))
        self.assertEqual(a.version(1)["content_availability"],"incomplete_file")
        self.assertIsNone(a.open_media(1))

    def test_disk_reserve(self):
        self.f.message(mid=1,document=dict(file_id="x",file_size=800))
        a=self.f.store.archive
        with patch("dialog_archive.shutil.disk_usage",return_value=SimpleNamespace(free=2**20)):
            self.assertIsNone(a.candidate(self.f.path.parent))
        self.assertEqual(a.version(1)["content_availability"],"disk_reserve")


class Stream(unittest.IsolatedAsyncioTestCase):
    async def test_declared(self):
        async def route(req):
            if req.method=="POST":
                return httpx.Response(200,json={"ok":True,"result":{"file_path":"docs/a.pdf"}})
            return httpx.Response(200,headers={"content-length":str(MAX_FILE+1)},content=b"")
        api=AsyncTelegram("fake",native.bot.ApiError,native.Metrics(),transport=httpx.MockTransport(route))
        self.addAsyncCleanup(api.close)
        with self.assertRaises(MediaUnavailable) as caught:
            await api.fetch("file",MAX_FILE)
        self.assertEqual(caught.exception.reason,"telegram_size_limit")
