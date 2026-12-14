"""Offline trust: пакет, SHA и QA не могут одобрить сами себя."""
import copy,hashlib,json,tempfile,time,unittest,zipfile
import subprocess
from pathlib import Path
from ops.verify_local_release import (verify,Rejected,BASELINE,HISTORICAL_MEMORY_BASELINE,REPOSITORY,PRODUCT_GATES,
                                      MEMORY_ACCEPTANCE_SHA,NARRATION_BASELINE,NARRATION_CORPORA,SEARCH_RANKED_SHA,
                                      STABLE_VOICE,DEFERRED_GATES,LINUX_CHECKS,stable_scope)
class LocalReleaseTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root=Path(__file__).resolve().parents[1]
        stable_release='caf1f9ab6859fe0d9cbf0b2523a84d47a669118f'
        cls.stable_files={name:subprocess.check_output(['git','--no-pager','-C',str(root),'show',stable_release+':'+name])
                          for name in (*STABLE_VOICE,'journal_icons.py')}

    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name);self.stage=self.root/'stage';self.stage.mkdir();self.reports=self.root/'reports';self.reports.mkdir();self.sha='b'*40;self.now=time.time()
        (self.stage/'app.py').write_bytes(b'print(1)\n')
        for name,data in self.stable_files.items():
            (self.stage/name).write_bytes(data)
        manifest=''.join(self.digest(path)+'  '+path.name+'\n' for path in sorted(self.stage.iterdir()))
        (self.stage/'SHA256SUMS').write_text(manifest,encoding='utf-8',newline='\n')
        self.archive=self.root/'source.zip'
        with zipfile.ZipFile(self.archive,'w') as z:
            z.comment=self.sha.encode()
            for f in self.stage.iterdir():z.write(f,f.name)
        regression=dict(source_commit=self.sha,working_tree_dirty=False,result='PASS',scope='PORTABLE_FUNCTIONAL',tests_run=2,outcomes=[{'status':'PASS'},{'status':'PASS'}])
        exact=dict(quality_gate='PASS',local_execution=dict(source_commit=self.sha,working_tree_dirty=False))
        memory_metrics=dict(precision=.96,recall=.92,false_positive_rate=.005)
        search_metrics=dict(precision=.96,recall=.92,hard_negative_false_positive=.02)
        cgroup='/system.slice/telegram-journal-qa-resources-ab.service'
        limits={'cpu.max':'200000 100000','memory.max':'3984588800','memory.swap.max':'0'}
        ok=dict(result='PASS',source_commit=self.sha)
        values={
            'regression.json':regression,
            'baseline.json':{**regression,'source_commit':BASELINE},
            'memory-candidate.json':dict(source_commit=self.sha,working_tree_dirty=False,frozen_251_sha256='a'*64,historical_frozen_metrics=dict(precision=1,recall=.94)),
            'memory-baseline.json':dict(source_commit=HISTORICAL_MEMORY_BASELINE,frozen_251_sha256='a'*64,historical_frozen_metrics=dict(precision=1,recall=.85)),
            'context-252.json':dict(source_commit=self.sha,working_tree_dirty=False,expected_tasks=10,
                                    duplicates=0,cross_message_resolution=.9),
            'live-readiness-252.json':dict(source_commit=self.sha,**{
                name:dict(result='PASS',evidence='synthetic verifier fixture') for name in
                ('linux_release','resource_profile')}),
            'linux-rehearsal-252.json':dict(**ok,format=2,archive_sha256=self.digest(self.archive),baseline=BASELINE,
                                          scope='ISOLATED_LINUX_INSTALL_ROLLBACK',synthetic_only=True,
                                          cgroup='0::/system.slice/telegram-journal-qa-lifecycle-ab.service',
                                          checks=dict.fromkeys(LINUX_CHECKS,'PASS')),
            'resource-profile.json':dict(**ok,cgroup=cgroup,limits=limits,memory_peak_bytes=256*1024**2,
                                        memory_events=dict(oom=0,oom_kill=0,high=0),
                                        enforcement_probe=dict(result='PASS',cgroup=cgroup,limits=limits,
                                                               throttled_periods=7,memory_swap_current_bytes=0,observed_cpu_cores=1.95),
                                        stages=[dict(script=script,exit_code=0) for script in
                                                ('qa/benchmark_search_runtime_250.py','qa/profile_matrix_2511.py','qa/soak_incident_2503.py')]),
            'concurrency.json':dict(**ok,interactive_p95_under_2s=True,indexed_A_during_interactive=1),
            'profiles.json':dict(result='PASS',profiles=[dict(profiles=n,result='PASS',control_latency_p95_seconds=.8)
                                                       for n in (1,5,10,25,50)]),
            'soak.json':dict(platform='linux',result='PASS',actual_seconds=1800,restart_count=2,api_429_injected=1,
                            sqlite_integrity='PASS',final_readiness='READY',final_inbox=0,final_scheduler_liveness=True,
                            samples=[dict(scheduler_liveness=True)]),
            'nlp-quality.json':dict(**exact,metrics=memory_metrics),
            'memory-acceptance.json':dict(**exact,metrics=memory_metrics,corpus_sha256=MEMORY_ACCEPTANCE_SHA,independent_of_tuning=True),
            'deep-search.json':dict(**exact,evaluation='hybrid_runtime_v1',corpus_sha256=SEARCH_RANKED_SHA,
                                    pair_results=dict(test=search_metrics),
                                    ranked_results=dict(topic_hybrid=dict(**search_metrics,precision_at_5=.92,recall_at_5=.92,ndcg_at_5=.95,mrr=.95,correct_empty=1),
                                                        baseline_hybrid=dict(ndcg_at_5=.65,mrr=.8))),
        }
        for key,(checksum,count) in NARRATION_CORPORA.items():
            values[f'memory-narration-{key}.json']=dict(
                quality_gate='PASS',source_commit=self.sha,working_tree_dirty=False,comparison_commit=NARRATION_BASELINE,
                corpus_sha256=checksum,pairs=count,split=key,lost_previous_positives=[],metrics=memory_metrics)
        for name,value in values.items():(self.reports/name).write_text(json.dumps(value),encoding='utf-8')
        self.value=dict(repository=REPOSITORY,commit=self.sha,baseline=BASELINE,created_at=self.now,expires_at=self.now+3600,readiness='GO',gates={k:'PASS' for k in PRODUCT_GATES},deferred=dict(DEFERRED_GATES),archive_sha256=self.digest(self.archive),manifest_sha256=self.digest(self.stage/'SHA256SUMS'))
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
    def test_false_search_pass_rejected(self):self.update_report('deep-search.json',lambda d:d['pair_results']['test'].update(recall=.5));self.rejects()
    def test_search_ranked_recall_is_mandatory(self):self.update_report('deep-search.json',lambda d:d['ranked_results']['topic_hybrid'].update(recall_at_5=.84));self.rejects()
    def test_search_evidence_from_other_commit_rejected(self):self.update_report('deep-search.json',lambda d:d['local_execution'].update(source_commit='c'*40));self.rejects()
    def test_memory_regression_rejected(self):self.update_report('memory-candidate.json',lambda d:d['historical_frozen_metrics'].update(recall=.89));self.rejects()
    def test_memory_acceptance_must_be_held_out(self):self.update_report('memory-acceptance.json',lambda d:d.update(independent_of_tuning=False));self.rejects()
    def test_narration_cannot_pass_after_losing_a_previous_true_positive(self):
        self.update_report('memory-narration-audit.json',lambda d:d.update(lost_previous_positives=['001-pos']));self.rejects()
    def test_narration_audit_is_bound_to_its_corpus(self):
        self.update_report('memory-narration-audit.json',lambda d:d.update(corpus_sha256='a'*64));self.rejects()
    def test_baseline_other_sha_rejected(self):self.update_report('baseline.json',lambda d:d.update(source_commit='c'*40));self.rejects()
    def test_unverified_linux_rehearsal_cannot_be_approved(self):
        self.update_report('linux-rehearsal-252.json',lambda d:d['checks'].pop('reinstall_runtime'));self.rejects()
    def test_host_memory_throttling_cannot_be_approved(self):
        self.update_report('resource-profile.json',lambda d:d['memory_events'].update(high=1));self.rejects()
    def test_two_vcpu_profile_requires_matching_throttled_control(self):
        self.update_report('resource-profile.json',lambda d:d['enforcement_probe'].update(
            throttled_periods=0,method='two_vcpu_capacity_and_positive_control',boot_id='synthetic-boot',
            host_cpus=2,effective_cpus=2))
        self.rejects()
        control=dict(result='PASS',source_commit=self.sha,boot_id='synthetic-boot',effective_cpus=2,
                     cgroup='/system.slice/telegram-journal-qa-cpu-control-ab.service',
                     limits={'cpu.max':'100000 100000','memory.max':'402653184','memory.swap.max':'0'},
                     throttled_periods=10,observed_cpu_cores=1.01)
        name='cpu-positive-control.json'
        (self.reports/name).write_text(json.dumps(control),encoding='utf-8');self.approve()
        self.assertEqual(self.check()['mode'],'LOCAL_VERIFIED')
        self.update_report(name,lambda d:d.update(boot_id='other-boot'));self.rejects()
    def test_windows_or_short_soak_cannot_be_approved(self):
        self.update_report('soak.json',lambda d:d.update(platform='win32',actual_seconds=120));self.rejects()
    def test_deferred_telegram_check_cannot_be_claimed_pass(self):
        self.value['deferred']['emoji_live']='PASS';self.approve();self.rejects()
    def test_stable_scope_rejects_reintroduced_experiments(self):
        entries={**STABLE_VOICE,'journal_icons.py':'0'*64}
        self.assertTrue(stable_scope(entries,b'unicode'))
        self.assertFalse(stable_scope({**entries,'voice_memory.py':'0'*64},b'unicode'))
        self.assertFalse(stable_scope({**entries,'voice_normalize.py':'0'*64},b'unicode'))
        self.assertFalse(stable_scope(entries,b'icon_custom_emoji_id'))
