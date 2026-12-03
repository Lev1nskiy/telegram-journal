"""DSUI V2: реальный архив/снимок/HTML, синтетические данные."""
import unittest,time
from unittest.mock import patch
from qa import test_search_ui_250 as legacy
from qa.search_fixture_250 import message,drain


class DetailTest(unittest.TestCase):
    setUp=legacy.SearchUITest.setUp
    command=legacy.SearchUITest.command
    state=legacy.SearchUITest.state
    callback=legacy.SearchUITest.callback
    queued=legacy.SearchUITest.queued
    def seed(self,count=7):
        for n in range(1,count+1):message(self.store,n,'билет '+str(n))
        drain(self.index);self.command('/search билет')
    def card(self):return self.search.render(*self.state())[0]
    def pick(self,index=0):self.callback('pick.'+str(self.state()[1]['results'][index]['version']))
    def test_DSUI01_DSUI02_numbered_list_and_one_settings_menu(self):
        self.seed();card=self.card();labels=[b['text'] for row in card.keyboard for b in row]
        self.assertIn('1',labels);self.assertNotIn('Контекст',labels);self.assertEqual(labels.count('⚙️ Поиск и фильтры'),1)
    def test_DSUI03_DSUI04_pick_exact_source_context_same_result(self):
        self.seed();self.pick(1);selected=self.state()[1]['selected'];self.assertIn('Результат 2',self.card().text)
        self.callback('detail.context');self.assertEqual(self.state()[1]['selected'],selected);self.assertIn('Найденное сообщение',self.card().text)
        self.callback('detail.source');self.assertIn('Архивный источник',self.card().text);self.assertNotIn('t.me/',self.card().text)
    def test_DSUI05_DSUI06_cross_page_detail_back_no_requery(self):
        self.seed();self.pick(3)
        with patch.object(self.search,'run_query',side_effect=AssertionError('navigation reran query')):
            self.callback('detail.next');self.assertEqual(self.state()[1]['page'],1)
            self.callback('results');self.assertEqual(self.state()[1]['page'],1)
            self.callback('prev');self.assertEqual(self.state()[1]['page'],0)
    def test_DSUI07_DSUI08_filters_keep_query_and_snapshot_navigation(self):
        self.seed();self.callback('search_settings');self.assertIn('Настройки поиска',self.card().text)
        self.callback('mode.exact');self.assertEqual(self.state()[1]['query'],'билет');self.assertEqual(self.state()[1]['mode'],'exact')
    def test_DSUI09_DSUI10_deleted_row_never_rebinds_numbered_button(self):
        self.seed();refs=self.state()[1]['results'];target=refs[1]['version']
        with self.store.db:self.store.db.execute('DELETE FROM ja_versions WHERE id=?',(refs[0]['version'],))
        self.callback('pick.'+str(target));self.assertEqual(self.state()[1]['selected']['version'],target)
        with self.store.db:self.store.db.execute('DELETE FROM ja_versions WHERE id=?',(target,))
        self.assertIn('больше недоступен',self.card().text)
    def test_DSUI11_DSUI12_forged_owner_revision_and_version(self):
        self.seed();self.callback('pick.999999');self.assertNotIn('selected',self.state()[1])
        before=self.state()[1]['revision'];self.callback('pick.1',owner=33);self.assertEqual(self.state()[1]['revision'],before)
        self.callback('next');self.callback('pick.1',revision=before);self.assertNotIn('selected',self.state()[1])
    def test_DSUI13_DSUI14_callbacks_fit_utf8_and_rapid_repeat_stales(self):
        self.seed();data=[b['callback_data'] for row in self.card().keyboard for b in row]
        self.assertTrue(all(len(v.encode())<64 for v in data));old=self.state()[1]['revision']
        self.pick();selected=self.state()[1]['selected'];self.callback('next',revision=old);self.assertEqual(self.state()[1]['selected'],selected)
    def test_DSUI15_DSUI16_long_html_emoji_has_safe_message_limit(self):
        message(self.store,1,'билет <script> '+('😀&<>'*3000));drain(self.index);self.command('/search билет');self.pick()
        card=self.card();self.assertLess(len(card.text.encode('utf-16-le'))//2,3900);self.assertNotIn('<script>',card.text)
    def test_DSUI17_DSUI18_no_llm_or_search_rerun_for_source(self):
        self.seed()
        with patch('intelligence_runtime.LocalProvider.infer',side_effect=AssertionError('LLM UI call')),patch.object(self.search,'run_query',side_effect=AssertionError('query UI call')):
            self.pick();self.callback('detail.source');self.callback('results')
    def test_DSUI19_DSUI20_one_fallback_budget_survives_revision_change(self):
        self.seed();token,state=self.state();marker=dict(token=token,revision=state['revision'])
        self.assertTrue(self.search.claim_fallback(11,marker));self.assertFalse(self.search.claim_fallback(11,marker))
        self.callback('next');self.assertFalse(self.search.claim_fallback(11,dict(token=token,revision=self.state()[1]['revision'])))
    def test_DSUI21_DSUI22_expired_or_stale_delivery_is_rejected(self):
        self.seed();token,state=self.state();marker=dict(token=token,revision=state['revision']);self.callback('next')
        self.assertFalse(self.search.delivery_valid(11,marker));self.assertFalse(self.search.delivery_valid(33,marker))
    def test_DSUI23_DSUI24_known_new_message_id_is_bound_to_current_revision(self):
        self.seed();token,state=self.state();marker=dict(token=token,revision=state['revision'])
        self.search.delivered(11,marker,{'message_id':123});self.assertEqual(self.state()[1]['message'],123)
        self.search.delivered(11,{**marker,'revision':999},{'message_id':456});self.assertEqual(self.state()[1]['message'],123)
