"""Независимые privacy/lifecycle/failure-регрессии с настоящими Fernet и SQLite."""
import json
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
from cryptography.fernet import Fernet
from qa.search_fixture_250 import profile,message,drain,FixtureEncoder
from search_index import SearchIndexManager,QUEUE_LIMIT
from search_contracts import parse_query
from search_providers import HybridSearchProvider
import bot_22_experimental as bot


class IndexTest(unittest.TestCase):
    def setUp(self):
        self.store,self.index=profile()
        self.addCleanup(self.store.db.close)
        self.now=int(time.time())

    def query(self,text,**kwargs):
        return HybridSearchProvider(self.index).search(parse_query(11,text,now=time.time(),**kwargs))

    def test_encrypted_index_has_no_plaintext_or_raw_vectors(self):
        message(self.store,text='SYNTHETIC_PRIVATE_NEEDLE')
        drain(self.index)
        payload=self.store.db.execute('SELECT payload FROM js_documents').fetchone()[0]
        self.assertNotIn(b'SYNTHETIC_PRIVATE_NEEDLE',payload)
        self.assertNotIn('SYNTHETIC_PRIVATE_NEEDLE','\n'.join(self.store.db.iterdump()))
        self.assertTrue(self.query('--exact SYNTHETIC_PRIVATE_NEEDLE'))

    def test_real_voice_completion_binds_durable_audio_to_search_transcript(self):
        from voice_asr import VoiceConfig
        with tempfile.TemporaryDirectory() as folder,patch('search_model._shared',FixtureEncoder()),patch.dict('os.environ',{'GROQ_API_KEY':'synthetic'}):
            account=bot.open_profile(Path(folder)/'voice.sqlite3',Fernet.generate_key())
            try:
                s=account.store;s.voice.root=Path(folder);now=int(time.time())
                s.voice.config=VoiceConfig(enabled=True,zdr_verified=True,verified_at=now)
                with s.db:
                    s.put(11,'owner');s.put(True,'conn','fixture')
                    s.put({'mode':'active','cid':'fixture','since':0,'days':30},'ja_policy',11,22)
                    m={'business_connection_id':'fixture','chat':{'id':22,'type':'private'},'from':{'id':22},
                       'date':now,'message_id':1,'voice':{'file_id':'synthetic-audio','duration':5}}
                    bot.handle(s,{'business_message':m},None,None,received_at=now)
                    key,data,_=s.voice.claim(now)
                    self.assertNotIn('voice',data['message'])
                    self.assertTrue(s.voice.complete(key,data,'Купи молоко завтра','GOOD',now))
                self.assertEqual(s.db.execute('SELECT count(*) FROM js_transcripts').fetchone()[0],1)
                version=s.db.execute('SELECT version FROM js_transcripts').fetchone()[0]
                self.assertEqual(s.search.index.read_source(version)['transcript'],'Купи молоко завтра')
            finally:account.close()

    def test_rebuild_and_access_rediscovery_do_not_report_stale_ready(self):
        message(self.store,text='Разрешённый источник')
        drain(self.index)
        self.assertEqual(self.index.diagnostics(11)['state'],'READY')
        self.index.rebuild()
        self.assertEqual(self.index.diagnostics(11)['state'],'BUILDING')
        drain(self.index)
        self.index.access_changed()
        self.assertEqual(self.index.diagnostics(11)['state'],'PARTIAL')

    def test_truncated_authenticated_index_header_is_repaired_without_query_failure(self):
        message(self.store,text='Разрешённый источник')
        drain(self.index)
        with self.store.db:
            self.store.db.execute('UPDATE js_documents SET payload=?',(self.store.cipher.encrypt(b'x'),))
        self.assertEqual(self.query('--semantic источник'),[])
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM js_documents').fetchone()[0],0)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM js_jobs').fetchone()[0],1)

    def test_own_source_and_foreign_owner_scope_fail_closed(self):
        message(self.store,text='билеты на поезд')
        drain(self.index)
        provider=HybridSearchProvider(self.index)
        self.assertTrue(provider.search(parse_query(11,'билеты',now=time.time())))
        self.assertEqual(provider.search(parse_query(33,'билеты',now=time.time())),[])
        self.assertEqual(provider.search(parse_query(11,'--chat 33 билеты',now=time.time())),[])
        self.assertEqual(self.index.diagnostics(33),{'state':'ERROR'})

    def test_source_delete_cascades_vectors_jobs_and_transcript(self):
        value=message(self.store,text=None,voice={'file_id':'synthetic','file_unique_id':'synthetic'})
        self.assertTrue(self.index.record_transcript(11,value,'синтетическая расшифровка','GOOD',time.time()))
        drain(self.index)
        with self.store.db:self.store.db.execute('DELETE FROM ja_messages')
        for table in ('ja_versions','js_documents','js_jobs','js_transcripts'):
            self.assertEqual(self.store.db.execute('SELECT count(*) FROM '+table).fetchone()[0],0)

    def test_retention_expiry_never_returns_result_and_releases_index(self):
        message(self.store,text='билет')
        drain(self.index)
        expiry=self.store.db.execute('SELECT expires FROM js_documents').fetchone()[0]
        self.assertIsNone(self.index.read_source(1,expiry+1))
        self.index.claim(expiry+1)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM js_documents').fetchone()[0],0)

    def test_connection_disable_hides_content_counts_and_cancels_work(self):
        message(self.store,text='билет')
        drain(self.index)
        with self.store.db:
            self.store.put(False,'conn','fixture')
            self.index.access_changed()
        self.assertEqual(self.query('билет'),[])
        self.assertEqual(self.index.diagnostics(11)['indexed'],0)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM js_documents').fetchone()[0],0)

    def test_restore_allowed_access_resumes_bounded_discovery(self):
        message(self.store,text='билет')
        with self.store.db:self.store.put(False,'conn','fixture')
        drain(self.index)
        with self.store.db:
            self.store.put(True,'conn','fixture');self.index.access_changed()
        drain(self.index)
        self.assertTrue(self.query('--exact билет'))

    def test_edit_invalidates_old_snapshot_and_versions_deduplicate(self):
        message(self.store,text='билет на поезд',now=self.now)
        message(self.store,text='билет на самолёт',now=self.now,kind='edited_business_message',edit_date=self.now+1)
        drain(self.index)
        self.assertEqual(len(self.query('билет')),1)
        old=self.query('--exact --versions all поезд')
        self.assertEqual(len(old),1)
        self.assertEqual(self.query('--exact --versions latest поезд'),[])

    def test_race_edit_and_delete_do_not_publish_claimed_vector(self):
        message(self.store,text='билет')
        claimed=self.index.claim()[0]
        with self.store.db:self.store.db.execute('DELETE FROM ja_messages')
        self.assertFalse(self.index.complete(claimed,self.index.encoder.encode(claimed['chunks'])))
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM js_documents').fetchone()[0],0)

    def test_model_change_requires_rebuild_not_vector_reuse(self):
        message(self.store,text='билет');drain(self.index)
        encoder=FixtureEncoder();encoder.model_id='synthetic-v2'
        changed=SearchIndexManager(self.store,encoder)
        self.assertEqual(changed.db.execute('SELECT count(*) FROM js_documents').fetchone()[0],0)
        drain(changed)
        self.assertEqual(changed.db.execute('SELECT model FROM js_documents').fetchone()[0],'synthetic-v2')

    def test_wrong_key_cannot_decode_foreign_index(self):
        message(self.store,text='SYNTHETIC_PRIVATE');drain(self.index)
        payload=self.store.db.execute('SELECT payload FROM js_documents').fetchone()[0]
        with self.assertRaises(Exception):Fernet(Fernet.generate_key()).decrypt(payload)

    def test_valid_blob_rebound_to_another_archive_version_is_rejected(self):
        message(self.store,1,'билет');message(self.store,2,'секрет')
        blob=self.store.db.execute('SELECT data FROM ja_versions WHERE id=1').fetchone()[0]
        with self.store.db:self.store.db.execute('UPDATE ja_versions SET data=? WHERE id=2',(blob,))
        self.assertIsNone(self.index.read_source(2))
        drain(self.index)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM js_documents').fetchone()[0],1)

    def test_ciphertext_index_binding_and_corruption_fail_closed(self):
        message(self.store,1,'билет');message(self.store,2,'секрет');drain(self.index)
        payload=self.store.db.execute('SELECT payload FROM js_documents WHERE version=1').fetchone()[0]
        with self.store.db:self.store.db.execute('UPDATE js_documents SET payload=? WHERE version=2',(payload,))
        rows=list(self.index.rows(time.time()))
        with self.assertRaises(ValueError):self.index.decode(rows[1],time.time())
        with self.store.db:self.store.db.execute('UPDATE js_documents SET payload=? WHERE version=1',(b'broken',))
        self.assertIsNone(self.index.read_source(9999))

    def test_restricted_sources_and_unavailable_transcripts_are_excluded(self):
        message(self.store,1,'private',has_protected_content=True)
        self.assertIsNone(self.index.read_source(1))
        self.assertFalse(self.index.record_transcript(11,{'business_connection_id':'fixture','chat':{'id':22},'message_id':1},'private','GOOD',time.time()))
        drain(self.index)
        self.assertEqual(self.query('--exact private'),[])

    def test_queue_is_bounded_and_replay_is_idempotent(self):
        for n in range(QUEUE_LIMIT+10):message(self.store,n+1,'синтетический текст',now=self.now)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM js_jobs').fetchone()[0],QUEUE_LIMIT)
        message(self.store,1,'синтетический текст',now=self.now)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM ja_versions').fetchone()[0],QUEUE_LIMIT+10)

    def test_expired_lease_resumes_and_failure_retries_are_bounded(self):
        message(self.store,text='билет')
        claim=self.index.claim(self.now)[0]
        repeated=self.index.claim(claim['lease']+1)[0]
        self.assertEqual(repeated['version'],claim['version'])
        self.assertFalse(self.index.complete(claim,self.index.encoder.encode(claim['chunks'])))
        for attempt in range(4):
            with self.store.db:self.index.fail(1,'SYNTHETIC_FAILURE',self.now+attempt*1000)
            self.index.claim(self.now+(attempt+1)*1000)
        self.assertEqual(self.store.db.execute('SELECT state FROM js_jobs').fetchone()[0],'FAILED')

    def test_nonfinite_vectors_are_rejected(self):
        message(self.store,text='билет');claim=self.index.claim()[0]
        self.assertFalse(self.index.complete(claim,np.full((len(claim['chunks']),8),np.nan,dtype=np.float32)))

    def test_transcript_update_invalidates_vector_and_preserves_source(self):
        value=message(self.store,text=None,voice={'file_id':'synthetic'})
        self.assertTrue(self.index.record_transcript(11,value,'старый билет','GOOD',time.time()))
        drain(self.index)
        self.assertTrue(self.index.record_transcript(11,value,'новый маршрут','GOOD',time.time()))
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM js_documents').fetchone()[0],0)
        self.assertEqual(self.index.read_source(1)['transcript'],'новый маршрут')
        drain(self.index)
        self.assertTrue(self.query('--exact --transcript маршрут'))

    def test_persistent_index_and_pending_job_survive_reopen(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'synthetic.sqlite3';key=Fernet.generate_key()
            store,index=profile(path,key=key);message(store,text='билет');drain(index)
            message(store,2,'самолёт');store.db.close()
            store,index=profile(path,key=key)
            try:
                self.assertEqual(store.db.execute('SELECT count(*) FROM js_documents').fetchone()[0],1)
                drain(index)
                self.assertEqual(store.db.execute('SELECT count(*) FROM js_documents').fetchone()[0],2)
            finally:store.db.close()


class QueryTest(unittest.TestCase):
    def test_explicit_filters_combine_and_legacy_chat_syntax_is_preserved(self):
        q=parse_query(11,'22 --semantic --type voice --incoming --transcript --from 2026-11-01 --to 2026-11-30 билеты',now=time.time())
        self.assertEqual(q.filters.chat,22);self.assertEqual(q.filters.media,'voice')
        self.assertTrue(q.filters.transcript);self.assertEqual(q.search_mode,'semantic')
        self.assertGreater(q.filters.before,q.filters.after)

    def test_ambiguous_time_is_not_silently_removed(self):
        q=parse_query(11,'встреча в начале месяца',now=time.time())
        self.assertIsNone(q.filters.after);self.assertIn('начале месяца',q.query);self.assertTrue(q.notices)

    def test_exact_mode_does_not_reinterpret_source_words_as_filters(self):
        q=parse_query(11,'--exact голосовом вчера',now=time.time())
        self.assertEqual(q.query,'голосовом вчера');self.assertIsNone(q.filters.media);self.assertIsNone(q.filters.after)

    def test_invalid_filters_and_date_order_are_rejected(self):
        for text in ('--type invalid билет','--from 2026-12-02 --to 2026-11-01 билет','--chat -1 билет','--unknown билет'):
            with self.subTest(text=text),self.assertRaises(ValueError):parse_query(11,text,now=time.time())
