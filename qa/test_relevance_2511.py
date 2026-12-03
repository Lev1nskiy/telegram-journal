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
