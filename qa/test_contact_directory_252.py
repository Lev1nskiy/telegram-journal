"""Проверки справочника через зашифрованный тестовый профиль и обычные callback."""
import time
import unittest

from deep_search import DeepSearch
from qa.search_fixture_250 import drain, profile


class ContactDirectoryTest(unittest.TestCase):
    def setUp(self):
        self.store, index = profile()
        self.addCleanup(self.store.db.close)
        self.now = int(time.time()) - 10
        self.search = DeepSearch(self.store, self.store.archive.notify, self.store.archive.fmt_time, encoder=index.encoder)
        self.store.search = self.search
        self.directory = self.store.archive.access.directory

    def observe(self, chat, *, name='Мария', tag='example_maria', mid=1, text='презентация',
                offset=0, protected=False):
        stamp = self.now + offset
        policy = {'mode': 'active', 'cid': 'fixture', 'since': 0, 'days': 30}
        payload = {'business_connection_id': 'fixture', 'message_id': mid, 'date': stamp, 'text': text,
                   'chat': {'id': chat, 'type': 'private', 'first_name': name, 'username': tag},
                   'from': {'id': chat, 'first_name': name}, 'has_protected_content': protected}
        with self.store.db:
            self.store.put(policy, 'ja_policy', 11, chat)
            archive = self.store.archive
            archive.capture(11, archive.scope(11, chat), 'business_message', payload, policy, stamp)

    def state(self):
        token = self.store.get('ds_active', 11)
        return token, self.search.valid(11, token)

    def command(self, text):
        with self.store.db:
            self.search.command(11, text)

    def callback(self, action, *, actor=11):
        token, state = self.state()
        update = dict(id='synthetic', data=self.search.callback_data(token, state, action),
                      message={'chat': {'id': 11}, 'message_id': 100}, **{'from': {'id': actor}})
        with self.store.db:
            self.search.callback(11, update)

    def test_rename_and_reuse_offer_a_choice(self):
        self.observe(22, mid=1)
        self.observe(22, tag='example_rename', mid=2, offset=1)
        self.observe(23, name='Другая Мария', offset=2)
        candidates = self.directory.find(11, 'https://t.me/example_maria')
        self.assertEqual([entry.chat for entry in candidates], [23, 22])
        self.assertIn('ранее @example_maria', candidates[1].label('@example_maria'))
        self.assertEqual(self.directory.find(11, '@example_mari'), [])

    def test_name_alias_layout_and_favorite_with_encrypted_rows(self):
        self.observe(22)
        with self.store.db:
            self.assertTrue(self.directory.set_preferences(11, 22, favorite=True, alias='Дизайнер'))
            self.assertTrue(self.directory.choose(11, 22))
        for query in ('АРИЯ', 'марйя', 'vfhbz', 'дизайн'):
            with self.subTest(query=query):
                self.assertEqual([entry.chat for entry in self.directory.find(11, query)], [22])
        self.assertEqual([entry.chat for entry in self.directory.find(11, mode='favorite')], [22])
        self.assertEqual([entry.chat for entry in self.directory.find(11, mode='last')], [22])
        self.assertEqual(self.directory.find(33, 'Мария'), [])
        (blob,) = self.store.db.execute('SELECT data FROM jc_contacts').fetchone()
        self.assertNotIn(b'example_maria', blob)
        self.assertNotIn('Дизайнер'.encode(), blob)

    def test_combined_query_stays_inside_the_chosen_archive(self):
        self.observe(22, text='презентация о поездах')
        self.observe(23, name='Анна', tag='example_anna', text='презентация о кулинарии')
        drain(self.search.index)
        self.command('/search @example_maria презентация')
        self.assertEqual(self.state()[1]['chat_choices'], [22])
        self.callback('chat.0', actor=33)
        self.assertIsNone(self.state()[1]['filters']['chat'])
        self.callback('chat.0')
        state = self.state()[1]
        self.assertEqual(state['filters']['chat'], 22)
        self.assertEqual([source['chat'] for _, source in self.search.visible(state)], [22])

    def test_csv_picker_rechecks_access_after_the_card_was_sent(self):
        self.observe(22)
        self.command('/archive_export_csv')
        self.assertEqual(self.state()[1]['chat_choices'], [22])
        with self.store.db:
            self.store.archive.revoke(11, 22)
        self.callback('chat.0')
        jobs = [self.store.unpack(row[0]) for row in self.store.db.execute('SELECT job FROM queue')]
        self.assertFalse(any('_archive_csv' in payload for _, payload in jobs))
        self.assertEqual(self.directory.find(11, '@example_maria'), [])
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM jc_contacts').fetchone()[0], 0)

    def test_csv_picker_materializes_only_the_selected_scope(self):
        self.observe(22)
        self.observe(23, name='Другой', tag='example_other', offset=1)
        self.command('/archive_export_csv')
        self.callback('chat.1')
        jobs = [(row[0], self.store.unpack(row[1])[1]) for row in self.store.db.execute('SELECT id,job FROM queue')]
        exports = [(ident, payload['_archive_csv']['chat']) for ident, payload in jobs if '_archive_csv' in payload]
        self.assertEqual([chat for _, chat in exports], [22])
        self.assertEqual(self.store.db.execute('SELECT scope FROM ja_queue WHERE id=?', (exports[0][0],)).fetchone()[0],
                         self.store.archive.scope(11, 22))

    def test_protected_content_does_not_enrich_directory(self):
        self.observe(22, name='Запрещённое', tag='example_restricted', protected=True)
        self.assertEqual(self.directory.find(11, '@example_restricted'), [])
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM jc_contacts').fetchone()[0], 0)
