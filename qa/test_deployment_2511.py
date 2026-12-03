"""FD: подделка exact-SHA evidence, обязательные jobs и read-only статус."""
import base64,hashlib,io,json,tempfile,time,unittest,zipfile
from pathlib import Path
from unittest.mock import patch
from ops.ci_evidence import verify,EvidenceError

class EvidenceTest(unittest.TestCase):
    def setUp(self):
        self.commit='b'*40;self.manifest='a'*64;self.workflow=b'trusted workflow\n';self.now=1796292000
        self.policy=dict(repository='owner/repo',repository_id=12,baseline='c'*40,profile='BASELINE',branch='release/rc',workflow_id=24,workflow_path='.github/workflows/qa.yml',workflow_sha256=hashlib.sha256(self.workflow).hexdigest(),required_jobs=['regression','systemd','integration'],artifact_name='qa-candidate',minimum_tests=2)
        self.evidence=dict(repository='owner/repo',baseline='c'*40,profile='BASELINE',commit=self.commit,manifest_sha256=self.manifest,run_id=10,artifact_id=20)
        self.run=dict(head_sha=self.commit,repository={'id':12},head_repository={'id':12},workflow_id=24,path=self.policy['workflow_path'],head_branch='release/rc',event='push',status='completed',conclusion='success',created_at='2026-12-03T10:00:00Z')
        self.jobs=dict(total_count=3,jobs=[dict(name=n,status='completed',conclusion='success') for n in self.policy['required_jobs']])
        self.report=dict(source_commit=self.commit,manifest_sha256=self.manifest,github_run_id='10',result='PASS',tests_run=2,pass_=2,fail=0,errors=0,skip=0,outcomes=[{'test':'a','status':'PASS'},{'test':'b','status':'PASS'}]);self.report['pass']=self.report.pop('pass_')
        self.artifact=dict(expired=False,name='qa-candidate',workflow_run=dict(id=10,head_sha=self.commit));self.corrupt=False
    def request(self,path):
        if path=='/actions/runs/10':return self.run
        if path.startswith('/contents/'):return dict(content=base64.b64encode(self.workflow).decode())
        if '/jobs?' in path:return self.jobs
        buffer=io.BytesIO()
        with zipfile.ZipFile(buffer,'w') as archive:archive.writestr('report.json',json.dumps(self.report))
        raw=buffer.getvalue()
        if path=='/actions/artifacts/20':return dict(**self.artifact,digest='sha256:'+hashlib.sha256(raw).hexdigest())
        if path.endswith('/zip'):return raw+b'corrupt' if self.corrupt else raw
        raise AssertionError(path)
    def check(self):return verify(self.policy,self.evidence,self.commit,self.manifest,self,now=self.now)
    def rejects(self):
        with self.assertRaises(EvidenceError):self.check()
    def test_FD01_valid_exact_sha(self):self.assertEqual(self.check()['mode'],'VERIFIED_FAST')
    def test_FD02_other_sha(self):self.evidence['commit']='d'*40;self.rejects()
    def test_FD03_wrong_run_head(self):self.run['head_sha']='d'*40;self.rejects()
    def test_FD04_wrong_repository(self):self.run['head_repository']['id']=99;self.rejects()
    def test_FD05_changed_workflow(self):self.workflow=b'forged';self.rejects()
    def test_FD06_other_workflow_id(self):self.run['workflow_id']=25;self.rejects()
    def test_FD07_failing_job(self):self.jobs['jobs'][0]['conclusion']='failure';self.rejects()
    def test_FD08_skipped_job(self):self.jobs['jobs'][1]['conclusion']='skipped';self.rejects()
    def test_FD09_missing_job(self):self.jobs['jobs'].pop();self.rejects()
    def test_FD10_wrong_manifest(self):self.evidence['manifest_sha256']='d'*64;self.rejects()
    def test_FD11_expired_artifact(self):self.artifact['expired']=True;self.rejects()
    def test_FD12_bad_artifact_digest(self):self.corrupt=True;self.rejects()
    def test_FD13_other_artifact_run(self):self.artifact['workflow_run']['id']=99;self.rejects()
    def test_FD14_report_skip(self):self.report['skip']=1;self.rejects()
    def test_FD15_incomplete_tests(self):self.report['tests_run']=1;self.rejects()
    def test_FD16_other_profile(self):self.evidence['profile']='ACTIVE';self.rejects()
    def test_FD17_old_evidence(self):self.now+=15*86400;self.rejects()
    def test_FD18_report_claim_without_pass_outcomes(self):self.report['outcomes'][0]['status']='SKIP';self.rejects()

class DiagnosticsTest(unittest.TestCase):
    def test_pid_reuse_does_not_claim_live_installer(self):
        from ops.deployment_status import status
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);attempt='b'*8+'-'+ 'b'*4+'-'+ 'b'*4+'-'+ 'b'*4+'-'+ 'b'*12;(root/attempt).mkdir()
            (root/attempt/'status.json').write_text(json.dumps(dict(pid=12,process_start='old',heartbeat=time.time()-20,started_at=time.time()-30)))
            with patch('ops.deployment_status.process_start',return_value='new'):self.assertFalse(status(root,attempt)['process_alive'])
    def test_status_rejects_path_traversal(self):
        from ops.deployment_status import status
        with self.assertRaises(ValueError):status(Path('.'),'../../etc/passwd')


class BackupChecksumTest(unittest.TestCase):
    def test_backup_bytes_and_sidecar_name_are_both_verified(self):
        from ops.deployment_receipt_2511 import verify_encrypted_backup

        payload = b'age-encryption.org/v1\nsynthetic ciphertext'
        with tempfile.TemporaryDirectory() as folder:
            backup = Path(folder) / 'application-fixture.tar.gz.age'
            backup.write_bytes(payload)
            # Windows can exercise content verification. POSIX path and file
            # permission enforcement is exercised by the real installer.
            sidecar = f'{hashlib.sha256(payload).hexdigest()}  {backup.name}\n'.encode()
            with patch('ops.deployment_receipt_2511.root_path'), \
                    patch('ops.deployment_receipt_2511.stat.S_ISREG', return_value=True), \
                    patch.object(Path, 'stat', return_value=type('PrivateMode', (), {'st_mode': 0o600})()), \
                    patch('ops.deployment_receipt_2511.protected_read', return_value=sidecar) as read:
                verify_encrypted_backup(backup)
                read.return_value = sidecar.replace(backup.name.encode(), b'another.tar.gz.age')
                with self.assertRaises(ValueError):
                    verify_encrypted_backup(backup)
                read.return_value = sidecar
                backup.write_bytes(payload + b'altered')
                with self.assertRaises(ValueError):
                    verify_encrypted_backup(backup)
