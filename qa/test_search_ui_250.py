"""Настоящие HTML-карточки и сессии на синтетическом профиле, без Telegram."""
import time
import unittest
from unittest.mock import patch
from qa.search_fixture_250 import profile,message,drain
from deep_search import DeepSearch


class SearchUITest(unittest.TestCase):
    def setUp(self):
        self.store,self.index=profile()
        self.addCleanup(self.store.db.close)
        self.search=DeepSearch(self.store,self.store.archive.notify,self.store.archive.fmt_time,encoder=self.index.encoder)
        self.store.search=self.search
        self.store.db.commit()

    def command(self,text):
        with self.store.db:self.search.command(11,text)

    def state(self):
        token=self.store.get('ds_active',11)
        return token,self.search.valid(11,token)

    def callback(self,action,*,owner=11,revision=None):
        token,state=self.state()
        value={'id':'synthetic-callback','from':{'id':owner},'message':{'chat':{'id':11},'message_id':100},
               'data':f"ds:{token}:{state['revision'] if revision is None else revision}:{action}"}
        with self.store.db:self.search.callback(11,value)

    def queued(self):
        return [self.store.unpack(blob) for (blob,) in self.store.db.execute('SELECT job FROM queue')]

    def test_empty_command_opens_native_search_and_diagnostics(self):
        self.command('/search')
        text=self.queued()[-1][1]
        self.assertIn('Deep Search',text['text']);self.assertTrue(text['reply_markup']['inline_keyboard'])
        self.callback('status')
        self.assertIn('Обработано версий',self.queued()[-2][1]['text'])

    def test_result_cards_show_qualitative_reason_and_real_archive_source(self):
        message(self.store,text='билеты вокзал поезд');drain(self.index)
        self.command('/search билеты')
        text=self.queued()[-1][1]['text']
        self.assertIn('Точное совпадение',text);self.assertNotIn('%',text)
        self.callback('source.0')
        text=self.queued()[-2][1]['text']
        self.assertIn('Архивный источник',text);self.assertNotIn('https://t.me/',text)

    def test_foreign_callback_and_stale_revision_never_render_archive(self):
        message(self.store,text='SYNTHETIC_PRIVATE');drain(self.index)
        self.command('/search SYNTHETIC_PRIVATE')
        before=len(self.queued());self.callback('source.0',owner=33)
        self.assertEqual(len(self.queued()),before)
        self.callback('filters');before=len(self.queued());self.callback('source.0',revision=0)
        self.assertEqual(len(self.queued()),before+1)
        self.assertNotIn('SYNTHETIC_PRIVATE',str(self.queued()[-1]))

    def test_revoke_and_delete_between_query_and_page_hide_excerpt_and_count(self):
        message(self.store,text='SYNTHETIC_PRIVATE');drain(self.index)
        self.command('/search SYNTHETIC_PRIVATE')
        with self.store.db:self.store.db.execute('DELETE FROM ja_messages')
        token,state=self.state();card,refs=self.search.render(token,state)
        self.assertNotIn('SYNTHETIC_PRIVATE',card.text.split('Режим:')[1])
        self.assertIn('Найдено: 0',card.text);self.assertEqual(refs,[])

    def test_filters_modes_and_query_input_keep_phrase(self):
        self.command('/search')
        self.callback('input')
        self.command('билет')
        self.callback('type.voice')
        self.assertEqual(self.state()[1]['query'],'билет')
        self.assertEqual(self.state()[1]['filters']['media'],'voice')
        self.callback('mode.exact')
        self.assertEqual(self.state()[1]['mode'],'exact')
        self.callback('reset');self.assertIsNone(self.state()[1]['filters']['media'])

    def test_pagination_snapshot_has_previous_and_is_stable_on_new_index(self):
        for mid in range(1,6):message(self.store,mid,'билет')
        drain(self.index);self.command('/search билет')
        first=list(self.state()[1]['results'])
        self.callback('next');self.assertEqual(self.state()[1]['page'],1)
        message(self.store,6,'билет');drain(self.index)
        self.callback('prev');self.assertEqual(self.state()[1]['results'],first)
        self.assertEqual(self.state()[1]['page'],0)

    def test_expired_session_drops_callback_and_stop_clears_input(self):
        self.command('/search');token,state=self.state()
        state['expires']=time.time()-1
        with self.store.db:self.store.put(state,'ds_session',11,token,expires_at=time.time()+10)
        self.assertIsNone(self.search.valid(11,token))
        self.command('/search');self.callback('input');self.command('/search_stop')
        self.assertIsNone(self.store.get('ds_input',11))

    def test_exact_legacy_chat_query_keeps_window_continuation(self):
        for mid in range(1,6):message(self.store,mid,'needle')
        with patch('archive_search.SCAN_LIMIT',2):
            self.command('/search 22 --exact needle')
            self.assertTrue(self.store.get('ds_legacy_exact',11))
            self.command('/search_next')
            self.assertTrue(any('Всего найдено: 4' in p.get('text','') for _,p in self.queued()))

    def test_exact_rejects_rebound_authenticated_ciphertext(self):
        message(self.store,1,'private_needle');message(self.store,2,'other')
        blob=self.store.db.execute('SELECT data FROM ja_versions WHERE id=1').fetchone()[0]
        with self.store.db:
            self.store.db.execute('DELETE FROM ja_versions WHERE id=1')
            self.store.db.execute('UPDATE ja_versions SET data=? WHERE id=2',(blob,))
        self.command('/search --exact private_needle')
        self.assertFalse(any('Найдено в архиве' in p.get('text','') for _,p in self.queued()))
