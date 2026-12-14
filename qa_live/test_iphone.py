from iphone import *
import unittest,contextlib,io
from unittest.mock import patch
class Phone(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory()
        cls.bot,cls.icons,cls.catalog=load_candidate(Path(cls.tmp.name))
    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.sent=[];self.reject=False
        async def call(method,**kw):
            if method=='answerCallbackQuery':return True
            if method=='sendMessage':
                self.sent.append(kw)
                if self.reject and '<tg-emoji' in kw['text']:
                    raise ApiFailure(400,'BUTTON_ICON_INVALID')
                result=dict(kw,message_id=len(self.sent))
                if kw.get('parse_mode')=='HTML':result['text']=re.sub('<[^>]+>','',kw['text'])
                if '<tg-emoji' in kw['text']:
                    result['entities']=[dict(type='custom_emoji',custom_emoji_id=self.catalog['assignments']['SEARCH'])]
                return result
            raise AssertionError
        self.p=Probe(self.bot,self.icons,self.catalog,Path(tmp.name),call)
        self.p.username='tjqa_demobot'
        self.addCleanup(self.p.close)
        m=patch('iphone.link',lambda *_:None);m.start();self.addCleanup(m.stop)
    def start(self,k,uid):
        return dict(update_id=k+1,message=dict(chat=dict(id=uid,type='private'),**{'from':dict(id=uid)},text='/start '+self.p.keys[k],message_id=1,date=int(time.time())))
    def click(self,theme,uid=11):
        mid,data=self.p.msgs[theme]
        return dict(callback_query={'id':'stub','from':{'id':uid},'message':{'chat':{'id':uid},'message_id':mid},'data':data})
    def test_only_dedicated(self):
        self.assertTrue(dedicated('Tjqa_demobot'))
        for s in ('ordinary_bot','tjqa_x','prod_tjqa_examplebot','@tjqa_demobot'):self.assertFalse(dedicated(s))
    async def test_old_or_stolen_callback(self):
        await self.p.update(self.start(0,11))
        await self.p.update(self.click('light',22))
        wrong=self.click('light');wrong['callback_query']['message']['message_id']+=1
        await self.p.update(wrong)
        self.assertEqual(self.p.done,set())
    async def test_start_private_only(self):
        bad=self.start(0,11);bad['message']['chat']['type']='group'
        await self.p.update(bad)
        await self.p.update(self.start(1,22))
        self.assertFalse(self.sent)
        await self.p.update(self.start(0,11))
        self.assertIn('Автоматизация чатов',self.sent[0]['text'])
        self.assertIn('/privacy',self.sent[0]['text'])
        with self.assertRaises(ValueError):await self.p.update(self.start(1,11))
    async def test_modes(self):
        await self.p.update(self.start(0,11))
        for theme in ['light','dark','standard']:
            await self.p.update(self.click(theme))
            await self.p.update(self.click(theme))
        self.assertEqual(self.p.checks['ios_light_dark'],'PASS')
        self.assertNotEqual(self.p.checks['unicode_fallback'],'PASS')
        self.assertEqual(len(self.sent),4)
    async def test_refusal(self):
        self.reject=True
        await self.p.update(self.start(0,11))
        self.assertEqual(len(self.sent),4)
        self.assertNotIn('<tg-emoji',self.sent[-2]['text'])
        self.assertNotIn('icon_custom_emoji_id',self.sent[-2]['reply_markup']['inline_keyboard'][0][0])
        await self.p.update(self.click('light'))
        self.assertNotEqual(self.p.checks['custom_buttons'],'PASS')
    async def test_business(self):
        await self.p.update(self.start(0,11))
        await self.p.update(self.start(1,22))
        await self.p.update({'update_id':3,'business_connection':{'id':'abc','user':{'id':11},'user_chat_id':11,'date':int(time.time()),'rights':{'can_reply':False},'is_enabled':True}})
        msg={'message_id':7,'business_connection_id':'abc','date':int(time.time()),'from':{'id':22,'first_name':'Тест'},'chat':{'id':22,'type':'private'},'text':self.p.phrase}
        for change in ({'text':'чужой текст'},{'from':{'id':33}},{'business_connection_id':'wrong'},{'forward_origin':{}}):
            await self.p.update({'business_message':msg|change})
            self.assertIsNone(self.p.db[0].store.archive.version(1))
        await self.p.update({'update_id':4,'business_message':msg})
        self.assertTrue(stored(self.p.db[0],self.p.db[1],self.p.phrase))
        self.assertNotIn(self.p.phrase,json.dumps(self.p.checks))
    async def test_refuse_webhook(self):
        async def call(method,**kwargs):
            if method=='getMe':return dict(username=self.p.username,can_connect_to_business=True)
            if method=='getWebhookInfo':return dict(url='https://example.org')
            raise AssertionError
        self.p.api=call
        with self.assertRaises(ValueError):await self.p.run(self.p.username)
if __name__=='__main__':unittest.main()
