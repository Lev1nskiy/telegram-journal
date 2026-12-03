"""SR: lifecycle/permission proof; synthetic vectors не измеряют NLP quality."""
import time,unittest
from unittest.mock import patch
import numpy as np
from qa.search_fixture_250 import profile,message,drain,FixtureEncoder
from search_contracts import parse_query
from search_providers import HybridSearchProvider
from search_model import ModelUnavailable
from search_relevance_v3 import context_text

class ConstantEncoder(FixtureEncoder):
    def encode(self,texts,**kwargs):return np.array([[1.,0,0,0,0,0,0,0] for _ in texts],dtype=np.float32)
class Reject:
    spec={'threshold':0}
    def scores(self,query,texts):return [-100.]*len(texts)
class Broken(Reject):
    def scores(self,query,texts):raise ModelUnavailable('SYNTHETIC_FAILURE')

class RelevanceTest(unittest.TestCase):
    def setUp(self):
        self.s,self.index=profile(encoder=ConstantEncoder());self.addCleanup(self.s.db.close);self.now=int(time.time())
    def search(self,text):
        p=HybridSearchProvider(self.index);r=p.search(parse_query(11,text,now=self.now));return r,p.status
    def test_SR_metadata_has_separate_semantic_projection(self):
        message(self.s,1,text=None,document=dict(file_id='synthetic',file_unique_id='synthetic',file_name='891de3c7-1716-4188-a3f1-aabb95c98661.mp4'))
        version=self.s.db.execute('SELECT id FROM ja_versions').fetchone()[0];source=self.index.read_source(version)
        self.assertEqual(source['semantic_text'],'');self.assertIn('.mp4',source['text']);drain(self.index)
        with patch('search_reranker.shared',return_value=None):self.assertEqual(self.search('--semantic погода')[0],[])
        rows,_=self.search('--exact 891de3c7-1716-4188-a3f1-aabb95c98661.mp4');self.assertEqual(len(rows),1);self.assertEqual(rows[0].match_reason,'Совпадение имени файла')
    def test_SR_zero_final_results_is_valid(self):
        for n in range(1,31):message(self.s,n,'Подготовь презентацию')
        drain(self.index)
        with patch('search_reranker.shared',return_value=Reject()):
            rows,state=self.search('--semantic погода');self.assertEqual(rows,[]);self.assertEqual(state['accepted'],0)
    def test_SR_exact_protected_from_reranker_rejection(self):
        message(self.s,1,'Утром была холодная погода');drain(self.index)
        with patch('search_reranker.shared',return_value=Reject()):self.assertEqual(len(self.search('погода')[0]),1)
    def test_SR_reranker_failure_keeps_retrieval_fallback(self):
        message(self.s,1,'Синтетический источник');drain(self.index)
        with patch('search_reranker.shared',return_value=Broken()):
            rows,state=self.search('--semantic погода');self.assertEqual(len(rows),1);self.assertEqual(state['relevance_state'],'RERANKER_FALLBACK')
    def test_SR_context_requires_explicit_recent_reply_and_authorized_parent(self):
        message(self.s,1,'Сегодня сильный мороз',now=self.now-30)
        message(self.s,2,'Одевайся теплее',now=self.now,reply_to_message={'message_id':1})
        version=self.s.db.execute('SELECT max(id) FROM ja_versions').fetchone()[0];source=self.index.read_source(version,self.now)
        text,linked=context_text(self.index,source,self.now);self.assertTrue(linked);self.assertIn('мороз',text)
        source['data']['sent_at']+=301;self.assertFalse(context_text(self.index,source,self.now)[1])
    def test_SR_bot_sources_are_not_archived_by_provenance(self):
        message(self.s,1,'Задача создана: погода',**{'from':{'id':22,'is_bot':True}})
        self.assertEqual(self.s.db.execute('SELECT count(*) FROM ja_versions').fetchone()[0],0)
    def test_SR_context_explains_the_parent_match_in_result(self):
        message(self.s,1,'Сегодня сильный мороз',now=self.now-30)
        message(self.s,2,'Одевайся теплее',now=self.now,reply_to_message={'message_id':1})
        drain(self.index)
        class ContextOnly:
            spec={'threshold':0}
            def scores(self,query,texts):return [1 if 'мороз' in text else -1 for text in texts]
        with patch('search_reranker.shared',return_value=ContextOnly()):
            rows,_=self.search('--semantic погода')
        child=next(v for v in rows if v.source_version==2)
        self.assertEqual(child.match_reason,'Контекстное совпадение')
        self.assertIn('мороз',child.excerpt);self.assertIn('Одевайся',child.excerpt)
    def test_SR_context_does_not_borrow_a_future_edit(self):
        message(self.s,1,'Сегодня сильный мороз',now=self.now-30)
        message(self.s,2,'Одевайся теплее',now=self.now,reply_to_message={'message_id':1})
        source=self.index.read_source(2,self.now)
        message(self.s,1,'Пришёл счёт за сервер',now=self.now-30,kind='edited_business_message',edit_date=self.now+1)
        self.assertFalse(context_text(self.index,source,self.now)[1])
    def test_SR_metadata_only_parent_and_invalid_reply_are_not_context(self):
        message(self.s,1,text=None,now=self.now-30,document=dict(file_id='x',file_unique_id='x',file_name='weather.mp4'))
        message(self.s,2,'Одевайся теплее',now=self.now,reply_to_message={'message_id':1})
        source=self.index.read_source(2,self.now);self.assertFalse(context_text(self.index,source,self.now)[1])
        source['data']['reply_to_message_id']=True
        self.assertFalse(context_text(self.index,source,self.now)[1])
    def test_SR_author_and_media_type_do_not_become_exact_text_matches(self):
        message(self.s,1,'Согласуй договор',**{'from':{'id':22,'first_name':'Погода','username':'weather'}})
        drain(self.index)
        self.assertEqual(self.search('--exact погода')[0],[])
        self.assertEqual(self.search('--exact weather')[0],[])
        self.assertEqual(self.search('--exact Текст')[0],[])
        with patch('search_reranker.shared',return_value=Reject()):
            self.assertEqual(self.search('погода')[0],[])
    def test_SR_normal_excerpt_excludes_uuid_but_file_query_preserved(self):
        filename='891de3c7-1716-4188-a3f1-aabb95c98661.mp4'
        message(self.s,1,'На улице мороз',document=dict(file_id='x',file_unique_id='x',file_name=filename))
        drain(self.index)
        with patch('search_reranker.shared',return_value=None):rows,_=self.search('--semantic погода')
        self.assertEqual(len(rows),1);self.assertEqual(rows[0].excerpt,'На улице мороз')
        exact,_=self.search('--exact '+filename)
        self.assertEqual(len(exact),1);self.assertIn(filename,exact[0].excerpt)
    def test_SR_existing_v2_cache_does_not_protect_author_as_exact_match(self):
        import json,struct
        from archive_search import normalize
        message(self.s,1,'Согласуй договор');drain(self.index)
        payload=self.s.db.execute('SELECT payload FROM js_documents WHERE version=1').fetchone()[0]
        raw=self.s.cipher.decrypt(payload);size=struct.unpack('<I',raw[:4])[0];meta=json.loads(raw[4:4+size])
        meta['text']+='\nПогода\nweather\nТекст';meta['folded']=normalize(meta['text'])
        header=json.dumps(meta,ensure_ascii=False,separators=(',',':')).encode()
        self.s.db.execute('UPDATE js_documents SET payload=? WHERE version=1',(self.s.cipher.encrypt(struct.pack('<I',len(header))+header+raw[4+size:]),))
        with patch('search_reranker.shared',return_value=Reject()):self.assertEqual(self.search('погода')[0],[])

    def test_topic_parser_preserves_content_query_and_explicit_media_filter(self):
        query=parse_query(11,'Найди документы для поездки',now=self.now)
        self.assertEqual(query.query,'документы для поездки')
        self.assertIsNone(query.filters.media)
        explicit=parse_query(11,'--type photo фотографии с отпуска',now=self.now)
        self.assertEqual(explicit.filters.media,'photo')
        self.assertEqual(explicit.query,'фотографии с отпуска')

    def test_topic_admission_and_reply_retrieval_do_not_require_dense_cutoff(self):
        self.index.encoder.spec={**self.index.encoder.spec,'topic_ranking':True,'threshold':2.0}
        message(self.s,1,'На шоссе гололёд',now=self.now-30)
        message(self.s,2,'Договорились',now=self.now,reply_to_message={'message_id':1})
        message(self.s,3,'Сегодня бюджет отдела',now=self.now-30)
        message(self.s,4,'Договорились',now=self.now,reply_to_message={'message_id':3})
        drain(self.index)
        rows,state=self.search('--semantic погода')
        self.assertEqual([v.source_id for v in rows],[1,2])
        self.assertEqual(state['relevance_state'],'TOPIC_HYBRID')
        self.assertIn('гололёд',rows[1].excerpt)
