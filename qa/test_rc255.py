import datetime
import html
import time
import unittest
from types import SimpleNamespace as NS
from qa import test_morning_briefing_251 as morning
from voice_intelligence import summarize,pages
from story_schedule import interval
from story_service import inspect_stories
from journal_icons import IconDispatch
from morning_wishes import DAWN,DAY,choose,wish


class Quality(unittest.TestCase):
    def test_speech(self):
        for text,expected in [
            ('Маша, забери ключ в шесть.', ['забери ключ']),
            ('Ну, блин, короче, встречу переносим на 16:40. Встречу переносим на 16:40.', ['16:40']),
            ('Купи молоко. Позвони врачу завтра. Отправь счёт до 18:00.', ['молоко','врачу','18:00']),
            ('Наверное, на выходных. Хотя я не уверен.', ['Наверное','не уверен']),
            ('Не отправляй заявку. Только уточни адрес.', ['Не отправляй','адрес']),
            (' '.join('Пока еду мимо '+w+'.' for w in 'дома парка вокзала леса пляжа моста'.split())+' Главное, билеты у Лены.', ['билеты у Лены'])]:
            out=summarize(text)
            for word in expected:self.assertIn(word.lower(),out.lower())
            self.assertNotIn('блин',out)
            for row in out.splitlines():
                if ' — ' in row:self.assertIn(row.split(' — ',1)[1],text)
        self.assertNotIn('задача',summarize('задача','LOW'))

    def test_noise_and_negation(self):
        self.assertIn('шум',summarize(' Продолжение следует...'))
        self.assertNotIn('блядь',summarize('Скинь документ, блядь!'))
        self.assertIn('не отправляй',summarize('Только не отправляй это сейчас.'))

    def test_original(self):
        raw='🌍<>&'*3000
        self.assertEqual(html.unescape(''.join(pages(raw))),raw)

    def test_catalog(self):
        d=IconDispatch.configured()
        self.assertTrue(d.available)
        for key in ('SEARCH','MORNING','TASKS','AUDIO','STATISTICS','BACK','ERROR'):
            self.assertTrue(d.registry.custom(key))
        original={'text':'Сводка','reply_markup':{'inline_keyboard':[[{'text':'Все задачи','callback_data':'ju:0123456789ab:1:view.all'}]]}}
        out=d.compose(original,'morning')
        self.assertIn('tg-emoji',out['text'])
        self.assertIn('icon_custom_emoji_id',out['reply_markup']['inline_keyboard'][0][0])
        self.assertEqual(out['reply_markup']['inline_keyboard'][0][0]['callback_data'],'ju:0123456789ab:1:view.all')

    def test_detail_and_full_text(self):
        from deep_search_ui import render
        ref=dict(version=1,reason="реплика")
        data=dict(sent_at=time.time(),media_type='voice')
        source=dict(data=data,availability='stored',transcript="Пришли письмо. "+'я'*3000,asr_quality='GOOD')
        search=NS(visible=lambda s:[(ref,source)],zone=lambda owner:'UTC',
                  callback_data=lambda token,state,action:action,archive=NS(author=lambda _: 'Тест'))
        state=dict(view='detail',owner=11,selected=ref)
        self.assertIn("кратко",render(search,'token',state)[0].text)
        state.update(detail_mode='transcript',voice_page=1)
        self.assertIn("2/2",render(search,'token',state)[0].text)
        search.visible=lambda s:[]
        self.assertNotIn("письмо",render(search,'token',state)[0].text)

    def test_book(self):
        self.assertGreaterEqual(len({wish(i) for i in range(len(DAWN)*len(DAY))}),10000)

    def test_digest(self):
        t=morning.MorningTest()
        self.addCleanup(t.doCleanups)
        t.setUp()
        for i in range(1,28):t.task(i)
        card=t.b.render(11,t.now,page=2)
        self.assertIn('Страница 3 из 3',card.text)
        self.assertIn('задача 27',card.text)
        self.assertNotIn('задача 20',card.text)
        a=choose(t.s,11,'2026-03-01',True)
        self.assertEqual(a,choose(t.s,11,'2026-03-01',True))
        self.assertNotEqual(a,choose(t.s,11,'2026-03-02',True))

    def test_fair(self):
        data={'active':3,'calls':7}
        self.assertGreater(interval(data,100,10,1),interval(data,1,0,1))
        self.assertGreater(interval(data,1,0,5),interval(data,1,0,1))


class Story(unittest.IsolatedAsyncioTestCase):
    async def test_categories(self):
        from telethon import types,functions
        now=datetime.datetime.now(datetime.timezone.utc)
        data=dict(owner=31,premium=True)
        def story(i,seconds):
            return types.StoryItem(i,now-datetime.timedelta(days=2),now+datetime.timedelta(seconds=seconds),None,out=True,views=NS(has_viewers=True))
        async def rpc(req):
            if isinstance(req,functions.stories.GetPeerStoriesRequest):
                return NS(stories=NS(peer=types.PeerUser(31),stories=[story(1,300)]))
            if isinstance(req,functions.stories.GetPinnedStoriesRequest):
                return NS(count=3,stories=[story(1,300),story(2,-100),story(3,-200)],pinned_to_top=[3])
            if isinstance(req,functions.stories.GetStoriesArchiveRequest):
                return NS(count=1,stories=[story(4,-1000)])
            return NS(count=0,views=[],users=[],next_offset=None)
        self.assertEqual(await inspect_stories(rpc,data,lambda:True),[])
        self.assertEqual({v['boundary'][1] for v in data['snapshots'].values()},{'active','archive','profile','pinned'})
        data['snapshots']['2']['missing']=[[91,'test','',1]]
        data['premium']=False
        data['last']=0
        self.assertEqual(await inspect_stories(rpc,data,lambda:True),[])
        async def broken(req):
            if isinstance(req,functions.stories.GetStoryViewsListRequest):
                return NS(count=1,views=[],users=[],next_offset='bad')
            return await rpc(req)
        data['last']=0
        self.assertEqual(await inspect_stories(broken,data,lambda:True),[])
        self.assertFalse(data['snapshots'])
        self.assertTrue(data['pause'])

    async def test_active_story_without_views_field_for_premium(self):
        from telethon import types,functions
        now=datetime.datetime.now(datetime.timezone.utc)
        data=dict(owner=31,premium=True)
        active=types.StoryItem(5,now-datetime.timedelta(minutes=5),
                               now+datetime.timedelta(hours=23),None,out=True,views=None)
        archived=types.StoryItem(6,now-datetime.timedelta(days=2),
                                 now-datetime.timedelta(days=1),None,out=True,views=None)
        async def rpc(req):
            if isinstance(req,functions.stories.GetPeerStoriesRequest):
                return NS(stories=NS(peer=types.PeerUser(31),stories=[active]))
            if isinstance(req,functions.stories.GetPinnedStoriesRequest):
                return NS(count=0,stories=[],pinned_to_top=[])
            if isinstance(req,functions.stories.GetStoriesArchiveRequest):
                return NS(count=1,stories=[archived])
            return NS(count=0,views=[],users=[],next_offset=None)
        self.assertEqual(await inspect_stories(rpc,data,lambda:True),[])
        self.assertEqual(data['active'],1)
        self.assertIn('5',data['snapshots'])
        self.assertEqual(data['snapshots']['5']['boundary'][1],'active')
        self.assertNotIn('6',data['snapshots'])


from qa import test_broadcast_runtime_247 as news,test_broadcast_runtime_248 as slow,test_voice_intelligence as voice


class UnicodeOnly:
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.runtime.icons.mode='STANDARD'


class NewsFallback(UnicodeOnly,news.BroadcastRuntimeTest):
    pass


class SlowFallback(UnicodeOnly,slow.BroadcastRuntimeTest):
    pass


class ReminderFallback(UnicodeOnly,voice.VoiceConcurrencyTest):
    pass
