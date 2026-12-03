"""Runner labels — не замена repository/workflow/identity/artifact trust."""
import unittest,base64,json,time
from ops.ci_evidence import verify_execution,EvidenceError,authorize_disposable
class RunnerTrustTest(unittest.TestCase):
    def job(self):return dict(runner_id=21,runner_name='journal-ci',labels=['self-hosted','Linux','X64','journal-ci'])
    def test_persistent_only_nonprivileged(self):verify_execution(dict(kind='self-hosted-persistent',runner_id=21,runner_name='journal-ci'),[self.job()],'NONPRIVILEGED')
    def test_labels_without_expected_identity_rejected(self):
        with self.assertRaises(EvidenceError):verify_execution(dict(kind='self-hosted-persistent',runner_id=22,runner_name='journal-ci'),[self.job()],'NONPRIVILEGED')
    def test_persistent_cannot_authorize_production(self):
        with self.assertRaises(EvidenceError):verify_execution(dict(kind='self-hosted-persistent',runner_id=21,runner_name='journal-ci'),[self.job()],'BASELINE')
    def test_unprovisioned_disposable_label_rejected(self):
        with self.assertRaises(EvidenceError):verify_execution(dict(kind='self-hosted-disposable'),[self.job()],'BASELINE')
    def test_selfhost_cannot_claim_github_hosted(self):
        with self.assertRaises(EvidenceError):verify_execution(dict(kind='github-hosted'),[self.job()],'BASELINE')

class DisposablePermitTest(unittest.TestCase):
    def setUp(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives import serialization
        self.key=Ed25519PrivateKey.generate();self.now=time.time()
        public=self.key.public_key().public_bytes(serialization.Encoding.Raw,serialization.PublicFormat.Raw)
        self.policy=dict(authority_ed25519=base64.b64encode(public).decode(),runner_id=99,runner_name='disposable-99',allowed_templates=['a'*64])
        self.binding=dict(repository='Lev1nskiy/telegram-journal',commit='b'*40,run_id=123)
        self.payload=dict(**self.binding,purpose='DISPOSABLE_CI_ONLY',runner_id=99,runner_name='disposable-99',template_sha256='a'*64,machine_id='machine',boot_id='boot',expires_at=self.now+3600)
    def signed(self):
        raw=json.dumps(self.payload,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()
        return dict(payload=self.payload.copy(),signature=base64.b64encode(self.key.sign(raw)).decode())
    def test_signed_exact_permit(self):self.assertEqual(authorize_disposable(self.policy,self.signed(),self.binding,self.now)['run_id'],123)
    def test_run_replay_rejected(self):
        with self.assertRaises(EvidenceError):authorize_disposable(self.policy,self.signed(),{**self.binding,'run_id':124},self.now)
    def test_commit_replay_rejected(self):
        with self.assertRaises(EvidenceError):authorize_disposable(self.policy,self.signed(),{**self.binding,'commit':'c'*40},self.now)
    def test_tampering_rejected(self):
        permit=self.signed();permit['payload']['boot_id']='other'
        with self.assertRaises(EvidenceError):authorize_disposable(self.policy,permit,self.binding,self.now)
    def test_expired_rejected(self):
        self.payload['expires_at']=self.now-1
        with self.assertRaises(EvidenceError):authorize_disposable(self.policy,self.signed(),self.binding,self.now)
    def test_unapproved_template_rejected(self):
        self.payload['template_sha256']='d'*64
        with self.assertRaises(EvidenceError):authorize_disposable(self.policy,self.signed(),self.binding,self.now)

class CgroupPolicyTest(unittest.TestCase):
    def test_exact_limits(self):
        from qa.cgroup_probe_2511 import validate
        validate({'cpu.max':'200000 100000','memory.max':'3984588800','memory.swap.max':'0'})
    def test_unlimited_or_weaker_limits_rejected(self):
        from qa.cgroup_probe_2511 import validate
        for key,value in [('cpu.max','max 100000'),('cpu.max','300000 100000'),('memory.max','max'),('memory.swap.max','1')]:
            with self.subTest(key=key),self.assertRaises(ValueError):validate({**{'cpu.max':'200000 100000','memory.max':'3984588800','memory.swap.max':'0'},key:value})
