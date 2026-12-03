"""Offline trust: пакет, SHA и QA не могут одобрить сами себя."""
import copy,hashlib,json,tempfile,time,unittest,zipfile
from pathlib import Path
from ops.verify_local_release import verify,Rejected,BASELINE,REPOSITORY,PRODUCT_GATES
class LocalReleaseTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name);self.stage=self.root/'stage';self.stage.mkdir();self.reports=self.root/'reports';self.reports.mkdir();self.sha='b'*40;self.now=time.time()
        (self.stage/'app.py').write_bytes(b'print(1)\n');manifest=hashlib.sha256((self.stage/'app.py').read_bytes()).hexdigest()+'  app.py\n';(self.stage/'SHA256SUMS').write_text(manifest,encoding='utf-8')
        self.archive=self.root/'source.zip'
        with zipfile.ZipFile(self.archive,'w') as z:
            z.comment=self.sha.encode()
            for f in self.stage.iterdir():z.write(f,f.name)
        regression=dict(source_commit=self.sha,working_tree_dirty=False,result='PASS',scope='PORTABLE_FUNCTIONAL',tests_run=2,outcomes=[{'status':'PASS'},{'status':'PASS'}])
        values={'regression.json':regression,'baseline.json':{**regression,'source_commit':BASELINE},'memory-candidate.json':dict(source_commit=self.sha,frozen_251_sha256='a'*64,historical_frozen_metrics=dict(precision=1,recall=.85)),'memory-baseline.json':dict(source_commit=BASELINE,frozen_251_sha256='a'*64,historical_frozen_metrics=dict(precision=1,recall=.85)),'nlp-quality.json':dict(quality_gate='PASS',metrics=dict(precision=.96,recall=.92,false_positive_rate=.005)),'deep-search.json':dict(quality_gate='PASS',reports=dict(test=dict(cross_encoder=dict(precision=.96,recall=.9,hard_negative_false_positive=.02))))}
        for name,value in values.items():(self.reports/name).write_text(json.dumps(value),encoding='utf-8')
        self.value=dict(repository=REPOSITORY,commit=self.sha,baseline=BASELINE,created_at=self.now,expires_at=self.now+3600,readiness='GO',gates={k:'PASS' for k in PRODUCT_GATES},archive_sha256=self.digest(self.archive),manifest_sha256=self.digest(self.stage/'SHA256SUMS'))
        self.policy=dict(repository=REPOSITORY,approved_commits=[self.sha],minimum_tests=1);self.approve()
    def digest(self,path):return hashlib.sha256(path.read_bytes()).hexdigest()
    def approve(self):
        self.value['reports']={f.name:self.digest(f) for f in self.reports.iterdir()}
        self.policy['approved_evidence_sha256']=hashlib.sha256(json.dumps(self.value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    def check(self):return verify(self.policy,{'payload':self.value},self.stage,self.archive,self.reports,self.sha,self.now)
    def rejects(self):
        with self.assertRaises((Rejected,ValueError)):self.check()
    def update_report(self,name,fn):
        path=self.reports/name;value=json.loads(path.read_bytes());fn(value);path.write_text(json.dumps(value),encoding='utf-8');self.approve()
    def test_owner_approved_local_evidence(self):self.assertEqual(self.check()['mode'],'LOCAL_VERIFIED')
    def test_payload_cannot_approve_itself(self):self.policy.pop('approved_evidence_sha256');self.rejects()
    def test_unapproved_sha(self):self.policy['approved_commits']=[];self.rejects()
    def test_altered_archive(self):self.archive.write_bytes(self.archive.read_bytes()+b'x');self.rejects()
    def test_altered_stage(self):(self.stage/'app.py').write_bytes(b'evil');self.rejects()
    def test_extra_stage_code(self):(self.stage/'extra.py').write_text('evil');self.rejects()
    def test_altered_report(self):(self.reports/'regression.json').write_text('{}');self.rejects()
    def test_expired_evidence(self):self.value['expires_at']=self.now-1;self.approve();self.rejects()
    def test_no_go_even_with_owner_approval(self):self.value['readiness']='NO_GO';self.approve();self.rejects()
    def test_missing_product_gate(self):self.value['gates'].pop('nlp_quality');self.approve();self.rejects()
    def test_dirty_test_source(self):self.update_report('regression.json',lambda d:d.update(working_tree_dirty=True));self.rejects()
    def test_skip_not_counted_as_pass(self):self.update_report('regression.json',lambda d:d['outcomes'][0].update(status='SKIP'));self.rejects()
    def test_false_nlp_pass_rejected(self):self.update_report('nlp-quality.json',lambda d:d['metrics'].update(precision=.8));self.rejects()
    def test_false_search_pass_rejected(self):self.update_report('deep-search.json',lambda d:d['reports']['test']['cross_encoder'].update(recall=.5));self.rejects()
    def test_memory_regression_rejected(self):self.update_report('memory-candidate.json',lambda d:d['historical_frozen_metrics'].update(recall=.7));self.rejects()
    def test_baseline_other_sha_rejected(self):self.update_report('baseline.json',lambda d:d.update(source_commit='c'*40));self.rejects()
