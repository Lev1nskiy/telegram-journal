"""Проверка материалов кандидата без отправки сообщений."""
import datetime,inspect,json,unittest,sys,os
from pathlib import Path
import qa.test_native_access as fixture
from telethon import functions,types
from tools.story_insights import Monitor,Incomplete,snapshot
from release_announcements import generate,load_notes
root=Path(fixture.bot.__file__).parent
class Materials(unittest.IsolatedAsyncioTestCase):
    def test_onboarding_reentry(self):
        f=fixture.NativeAccessTest()
        f.setUp()
        try:
            f.texts()
            for cmd in ('/start','/help','/connect'):
                f.command(cmd)
                body=f.jobs()[0][1]['text']
                for s in ('Telegram Business','/connect','/tasks','/dialogs','/privacy','/help','/stories','Groq','/search','/files','30 дней'):
                    self.assertIn(s,body)
                self.assertLessEqual(len(body),4096)
                f.texts()
            f.command('/stories')
            body=f.texts()
            self.assertIn('STORY_INSIGHTS.md',body)
            self.assertIn('Не отправляй',body)
        finally:f.doCleanups()
    def test_announcements(self):
        n=load_notes(version='2.5.3 RC')
        self.assertEqual(n['commit_binding'],'DEPLOYMENT_VERIFIED')
        for mode in ('compact','standard','detailed'):
            text=generate(n,mode)['text']
            self.assertIn('2.5.3 RC',text)
            self.assertNotIn('успешно установлено',text)
        self.assertIn('/stories',generate(n,'detailed')['text'])
    def test_story_docs(self):
        doc=(root/'docs/STORY_INSIGHTS.md').read_text(encoding='utf8')
        for term in ('Telethon==1.46.0','tools\\story_insights.py','api_hash','Ctrl+C','Устройства','терминале','скрытые'):
            self.assertIn(term,doc)
        self.assertTrue(bytes(functions.stories.GetStoryViewsListRequest(
            peer=types.InputPeerSelf(),id=123,offset='',limit=100)))
    async def test_real_types_and_missing(self):
        now=datetime.datetime.now(datetime.timezone.utc)
        async def fetch(offset):
            return types.stories.StoryViewsList(1,1,0,0,[types.StoryView(12,now)],[],[
                types.User(12,first_name='Тест',username='fixture')])
        before=await snapshot(fetch)
        m=Monitor(23,123)
        for value in (before,{},None,{},before,{}):self.assertFalse(m.observe(23,123,value,now))
        notice,=m.observe(23,123,{},now)
        self.assertIn('Причина неизвестна',notice)
        self.assertFalse(m.observe(23,123,{},now))
        with self.assertRaises(ValueError):m.observe(23,124,before,now)
    async def test_unknown_view_is_not_deletion(self):
        async def fetch(offset):
            return types.stories.StoryViewsList(1,1,0,0,[object()],[],[])
        with self.assertRaises(Incomplete):await snapshot(fetch)
    async def test_repeated_offset(self):
        async def fetch(offset):
            return types.stories.StoryViewsList(3,3,0,0,[types.StoryView(12,None)],[],[types.User(12)],'same')
        with self.assertRaises(Incomplete):await snapshot(fetch)
