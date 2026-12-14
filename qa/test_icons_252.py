"""Проверяем рендер и однозначный fallback без настоящей отправки Telegram."""
import unittest

from bot_22_experimental import ApiError
from journal_icons import EmojiRegistry, IconDispatch, heading


# Только синтетическая конфигурация адаптера, runtime-каталог из неё не создаётся.
def icons():
    return EmojiRegistry.from_catalog(dict(format=1, source='tgiosicons',
                                  stickers=[{'custom_emoji_id': '10001', 'emoji': '🔍', 'type':'custom_emoji'},
                                            {'custom_emoji_id': '10002', 'emoji': '💬', 'type':'custom_emoji'}],
                                  assignments={'SEARCH': '10001', 'CONTACTS': '10002'},
                                  verified_ids=['10001','10002']))


class IconsTest(unittest.IsolatedAsyncioTestCase):
    def payload(self):
        return dict(text=heading('search', 'Deep Search')+'\n<blockquote>Надпись 🔍 &amp; 💬</blockquote>',
                    parse_mode='HTML', chat_id=11, reply_markup={'inline_keyboard': [[
                    {'text': '💬 Диалог', 'callback_data': 'ds:123456789abc:4:chats'},
                    {'text': '💬 Имя', 'callback_data': 'ds:123456789abc:4:chat.0'}]]})

    def test_unknown_identifiers_are_rejected(self):
        with self.assertRaises(ValueError):
            EmojiRegistry.from_catalog(dict(format=1, source='tgiosicons', stickers=[], assignments={'search': '10001'}))

    def test_fallback_mode_and_source_text(self):
        payload = self.payload()
        self.assertIs(IconDispatch(icons(), mode='STANDARD').compose(payload), payload)
        rendered = IconDispatch(icons()).compose(payload)
        self.assertIn('<tg-emoji emoji-id="10001">🔍</tg-emoji>', rendered['text'])
        self.assertTrue(rendered['text'].endswith('<blockquote>Надпись 🔍 &amp; 💬</blockquote>'))
        first, second = rendered['reply_markup']['inline_keyboard'][0]
        self.assertEqual(first, dict(text='Диалог', callback_data='ds:123456789abc:4:chats',
                                     icon_custom_emoji_id='10002'))
        self.assertEqual(second, payload['reply_markup']['inline_keyboard'][0][1])
        self.assertNotIn('icon_custom_emoji_id', payload['reply_markup']['inline_keyboard'][0][0])

    def test_plain_service_text_is_escaped_without_editing_its_content(self):
        payload=dict(chat_id=11,text='Значение <тест> и 🔍')
        styled=IconDispatch(icons()).compose(payload,'SEARCH')
        self.assertEqual(styled['parse_mode'],'HTML')
        self.assertTrue(styled['text'].endswith('Значение &lt;тест&gt; и 🔍'))
        self.assertEqual(payload['text'],'Значение <тест> и 🔍')

    async def test_definite_emoji_rejection_falls_back_and_caches(self):
        dispatch = IconDispatch(icons())
        payload = self.payload(); sent = []
        async def call(method, _upload=None, **params):
            sent.append(params)
            if len(sent) == 1:
                raise ApiError(400, category='custom_emoji_rejected')
            return 12
        async def valid():
            return True
        self.assertEqual(await dispatch.send(call, ApiError, 'sendMessage', payload, None, valid), 12)
        self.assertEqual(sent[1], payload)
        await dispatch.send(call, ApiError, 'sendMessage', payload, None, valid)
        self.assertEqual(sent[2], payload)

    async def test_uncertain_delivery_is_never_repeated(self):
        dispatch = IconDispatch(icons()); sent = []
        async def call(method, _upload=None, **params):
            sent.append(params)
            raise ApiError(503, category='timeout')
        async def valid():
            return True
        with self.assertRaises(ApiError):
            await dispatch.send(call, ApiError, 'sendMessage', self.payload(), None, valid)
        self.assertEqual(len(sent), 1)


class CatalogTest(unittest.TestCase):
    def test_pack_previews_and_id_verification_share_one_catalog(self):
        from tools.fetch_ios_icons_252 import acquire, gallery
        sticker=dict(type='custom_emoji',custom_emoji_id='10001',emoji='🔍',
                     set_name='tgiosicons',thumbnail={'file_id':'synthetic-thumb'})
        calls=[]
        def telegram(method,**params):
            calls.append((method,params))
            return {'name':'tgiosicons','sticker_type':'custom_emoji','stickers':[sticker]} if method=='getStickerSet' else [sticker]
        data, previews=acquire(telegram,{'SEARCH':'10001'},
                              lambda value: ('.webp',b'synthetic image') if value=='synthetic-thumb' else None)
        self.assertEqual([v[0] for v in calls],['getStickerSet','getCustomEmojiStickers'])
        self.assertEqual(data['verified_ids'],['10001'])
        self.assertEqual(previews,{'previews/10001.webp':b'synthetic image'})
        self.assertIn('previews/10001.webp',gallery(data))
        self.assertIsNotNone(EmojiRegistry.from_catalog(data).custom('SEARCH'))
