"""Runner labels — не замена repository/workflow/identity/artifact trust."""
import unittest,base64,json,time
from ops.ci_evidence import verify_execution,EvidenceError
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

class CgroupPolicyTest(unittest.TestCase):
    def test_exact_limits(self):
        from qa.cgroup_probe_2511 import validate
        validate({'cpu.max':'200000 100000','memory.max':'3984588800','memory.swap.max':'0'})
    def test_unlimited_or_weaker_limits_rejected(self):
        from qa.cgroup_probe_2511 import validate
        for key,value in [('cpu.max','max 100000'),('cpu.max','300000 100000'),('memory.max','max'),('memory.swap.max','1')]:
            with self.subTest(key=key),self.assertRaises(ValueError):validate({**{'cpu.max':'200000 100000','memory.max':'3984588800','memory.swap.max':'0'},key:value})
