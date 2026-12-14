"""Независимый offline verifier. Устанавливается владельцем ВНЕ релиза.

Не обращается к GitHub, не исполняет код пакета, не изменяет систему.
"""
import argparse,hashlib,json,math,os,re,stat,time,zipfile
from pathlib import Path,PurePosixPath
REPOSITORY='Lev1nskiy/telegram-journal'
BASELINE='d657f9832db406037db7f5b0130f4a9e967584d2'
BASELINE_252='caf1f9ab6859fe0d9cbf0b2523a84d47a669118f'
VERSION_NEXT='2.5.3 RC'
LIVE_REPORTS={'real_asr':'real-asr.json','telegram_live':'telegram-live.json',
              'production_backup_restore':'production-backup-restore.json'}
HISTORICAL_MEMORY_BASELINE='8e2b0a05ad1534a458f28e1da5236ced8a5c69fd'
PRODUCT_GATES={'regression','baseline_regression','manifest','memory_compatibility','memory_acceptance','memory_narration','nlp_quality',
               'deep_search_quality','cross_message_quality','stable_scope','linux_release','resource_profile'}
STABLE_VOICE={
    'voice_asr.py':'fd82956472e6873fc8199629ea3c49c2221f6c508bc850799d337b964a7f3fa4',
    'voice_memory.py':'3f668e48a68142d97f0d67c6a37217fcbefa8cd2f693894ad0534959b3697f98',
    'voice_runtime.py':'833de2415d1f4aa92e25eff1f514bd17d4cf90da4ab1a6d213453f092acaced0',
    'requirements.lock':'20a4c8c1d89ca4a4bf932f409da9185a5612e4770d4530051a3fd3c7bff04064',
    'requirements-nlp.lock':'0f857c0b4c1a22aefdf9d6042f1932db4d5b02315d9c805397915b3af6436270',
}
DEFERRED_FILES={'voice_normalize.py','tools/fetch_ios_icons_252.py'}
DEFERRED_GATES={'emoji_live':'NOT_VERIFIED','voice_asr':'NOT_VERIFIED'}
MEMORY_ACCEPTANCE_SHA='3f15d5d6340164f26783a5ad87150845243d9d96d4d52c2ea26589d35aec413b'
NARRATION_BASELINE='16127773c3aaf953443ca4529362e6743de92894'
NARRATION_CORPORA={
    'development':('06ce90121ea4e6f15264430ce392bb9d83a6646d5bb9d071925fae4c23f82053',120),
    'audit':('8902c16b72099a48086827b2f8b0dcec2dda4ebd89469411826c318c7a1fa9f4',40),
}
SEARCH_RANKED_SHA='a4fafe001895d0276552e18d28ef3febbf9ec1d8ea31bca9eb1c5afb04fd348b'
QUALITY_REPORTS={'memory-candidate.json','memory-baseline.json','nlp-quality.json','memory-acceptance.json','deep-search.json',
                 'context-252.json','live-readiness-252.json',
                 'memory-narration-development.json','memory-narration-audit.json'}
NATIVE_REPORTS={'linux-rehearsal-252.json','resource-profile.json','concurrency.json','profiles.json','soak.json'}
LINUX_CHECKS={'protected_stage','baseline_bytes','candidate_manifest','dependencies','writable_stage_refused',
              'baseline_fixture','baseline_runtime','backup','backup_verification','backup_restore','restored_profile',
              'install','installed_bytes','migration','candidate_fixture','candidate_runtime','candidate_restart',
              'ambiguous_delivery_refused','rollback_guard','rollback','rollback_bytes','rollback_fixture','rollback_runtime',
              'reinstall','reinstall_migration','reinstall_runtime','original_key'}
class Rejected(ValueError):pass
def digest(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda:stream.read(1024**2),b''):h.update(block)
    return h.hexdigest()
def protected(path):
    path=Path(path).absolute()
    for entry in (*reversed(path.parents),path):
        st=entry.lstat()
        if stat.S_ISLNK(st.st_mode) or st.st_uid!=0 or st.st_mode&0o022:raise Rejected('ROOT_OWNED_PATH_REQUIRED')
    if not path.is_file() or path.stat().st_size>1024**2:raise Rejected('POLICY_FILE_INVALID')
    return path.read_bytes()
def protected_tree(path):
    path=Path(path).absolute()
    for entry in (*reversed(path.parents),path,*path.rglob('*')):
        st=entry.lstat()
        if stat.S_ISLNK(st.st_mode) or st.st_uid!=0 or st.st_mode&0o022:raise Rejected('ROOT_OWNED_TREE_REQUIRED')
def safe_name(name):
    path=PurePosixPath(name)
    if not name or path.is_absolute() or path.as_posix()!=name or '..' in path.parts or any(c in name for c in '\\:\r\n\0'):raise Rejected('UNSAFE_ARCHIVE_PATH')
    return name


def rate(value):
    return type(value) in (float,int) and math.isfinite(value) and 0<=value<=1


def thresholds(metrics,precision,recall,fpr,negative_key):
    values=[metrics.get(key) for key in ('precision','recall',negative_key)]
    return all(rate(value) for value in values) and values[0]>=precision and values[1]>=recall and values[2]<=fpr


def stable_scope(entries, icons):
    return ('journal_icons.py' in entries
            and all(entries.get(name)==checksum for name,checksum in STABLE_VOICE.items())
            and not DEFERRED_FILES.intersection(entries)
            and not any(marker in icons for marker in (b'tg-emoji',b'icon_custom_emoji_id',b'JOURNAL_ICON_CATALOG')))


def quality_gates(reports,commit,archive_sha256=None,*,next_release=False):
    def load(name):
        path=Path(reports)/name
        return json.loads(path.read_bytes()) if path.is_file() else {}

    def status(report,passed):
        if not report:return 'NOT_VERIFIED'
        return 'PASS' if passed else 'NO_GO'

    def exact(report):
        execution=report.get('local_execution',{})
        return execution.get('source_commit')==commit and execution.get('working_tree_dirty') is False

    candidate=load('memory-candidate.json')
    baseline=load('memory-baseline.json')
    historical=candidate.get('historical_frozen_metrics',{})
    old=baseline.get('historical_frozen_metrics',{})
    compatible=(candidate.get('source_commit')==commit and candidate.get('working_tree_dirty') is False
                and baseline.get('source_commit')==HISTORICAL_MEMORY_BASELINE and bool(candidate.get('frozen_251_sha256'))
                and candidate['frozen_251_sha256']==baseline.get('frozen_251_sha256')
                and all(rate(v.get(k)) for v in (historical,old) for k in ('precision','recall'))
                and historical['precision']>=old['precision']
                and historical['recall']>=max(.90,old['recall']))
    nlp=load('nlp-quality.json')
    fresh=load('memory-acceptance.json')
    narration={key:load(f'memory-narration-{key}.json') for key in NARRATION_CORPORA}
    def narration_ok(key, report):
        corpus, pairs = NARRATION_CORPORA[key]
        return (
            report.get('source_commit') == commit and report.get('working_tree_dirty') is False
            and report.get('comparison_commit') == NARRATION_BASELINE
            and report.get('corpus_sha256') == corpus and report.get('pairs') == pairs
            and report.get('split') == key and report.get('lost_previous_positives') == []
            and report.get('quality_gate') == 'PASS'
            and thresholds(report.get('metrics', {}), .95, .90, .01, 'false_positive_rate')
        )
    search=load('deep-search.json')
    ranked=search.get('ranked_results',{})
    hybrid=ranked.get('topic_hybrid',{})
    prior=ranked.get('baseline_hybrid',{})
    ranked_ok=(all(rate(hybrid.get(key)) for key in ('precision_at_5','recall_at_5','ndcg_at_5','mrr','correct_empty'))
               and all(rate(prior.get(key)) for key in ('ndcg_at_5','mrr'))
               and hybrid['precision_at_5']>=.90 and hybrid['recall_at_5']>=.85
               and hybrid['ndcg_at_5']>prior['ndcg_at_5'] and hybrid['mrr']>prior['mrr'] and hybrid['correct_empty']>=.95)
    context=load('context-252.json')
    resolved=context.get('cross_message_resolution')
    context_ok=(context.get('source_commit')==commit and context.get('working_tree_dirty') is False and rate(resolved)
                and resolved>=(.95 if next_release else .90) and context.get('duplicates')==0 and context.get('expected_tasks',0)>0)
    if next_release:
        context_ok = context_ok and context.get('false_positives') == 0
    linux=load('linux-rehearsal-252.json')
    linux_ok=(linux.get('format')==2 and linux.get('result')=='PASS' and linux.get('source_commit')==commit
              and archive_sha256 is not None and linux.get('archive_sha256')==archive_sha256
              and linux.get('baseline')==(BASELINE_252 if next_release else BASELINE) and linux.get('scope')=='ISOLATED_LINUX_INSTALL_ROLLBACK'
              and linux.get('synthetic_only') is True
              and bool(re.fullmatch(r'0::/system\.slice/telegram-journal-qa-lifecycle-[a-f0-9]+\.service',linux.get('cgroup','')))
              and all(linux.get('checks',{}).get(check)=='PASS' for check in LINUX_CHECKS))
    resource=load('resource-profile.json')
    concurrency=load('concurrency.json')
    profiles=load('profiles.json')
    soak=load('soak.json')
    limits=resource.get('limits',{})
    quota=re.fullmatch(r'([0-9]+) ([1-9][0-9]*)',limits.get('cpu.max',''))
    probe=resource.get('enforcement_probe',{})
    reference=load('cpu-positive-control.json')
    reference_limits=reference.get('limits',{})
    reference_quota=re.fullmatch(r'([0-9]+) ([1-9][0-9]*)',reference_limits.get('cpu.max',''))
    cpu_observed=(probe.get('throttled_periods',0)>0 or
                  (probe.get('method')=='two_vcpu_capacity_and_positive_control'
                   and probe.get('host_cpus')==probe.get('effective_cpus')==2
                   and 1.5<=probe.get('observed_cpu_cores',0)<=2.25
                   and reference.get('result')=='PASS' and reference.get('source_commit')==commit
                   and bool(probe.get('boot_id')) and reference.get('boot_id')==probe['boot_id']
                   and reference.get('cgroup')==resource.get('cgroup','').replace('qa-resources-','qa-cpu-control-')
                   and reference.get('effective_cpus')==2 and reference_quota is not None
                   and reference_quota[1]==reference_quota[2] and reference_limits.get('memory.max')=='402653184'
                   and reference_limits.get('memory.swap.max')=='0' and reference.get('throttled_periods',0)>0
                   and 0<reference.get('observed_cpu_cores',0)<=1.15))
    memory=resource.get('memory_events',{})
    stages=resource.get('stages',[])
    rows=profiles.get('profiles',[])
    samples=soak.get('samples',[])
    resource_ok=(resource.get('result')=='PASS' and resource.get('source_commit')==commit
                 and quota is not None and int(quota[1])==2*int(quota[2])
                 and limits.get('memory.max')=='3984588800' and limits.get('memory.swap.max')=='0'
                 and bool(re.fullmatch(r'/system\.slice/telegram-journal-qa-resources-[a-f0-9]+\.service',resource.get('cgroup','')))
                 and probe.get('result')=='PASS' and probe.get('cgroup')==resource['cgroup'] and probe.get('limits')==limits
                 and cpu_observed and probe.get('memory_swap_current_bytes')==0
                 and 0<probe.get('observed_cpu_cores',0)<=2.25 and 0<resource.get('memory_peak_bytes',0)<=3984588800
                 and all(memory.get(name)==0 for name in ('oom','oom_kill','high'))
                 and resource.get('memory_swap_peak_bytes') in (None,0)
                 and [row.get('script') for row in stages]==['qa/benchmark_search_runtime_250.py','qa/profile_matrix_2511.py','qa/soak_incident_2503.py']
                 and all(row.get('exit_code')==0 for row in stages)
                 and concurrency.get('source_commit')==commit and concurrency.get('result')=='PASS'
                 and concurrency.get('interactive_p95_under_2s') is True and concurrency.get('indexed_A_during_interactive',0)>0
                 and profiles.get('result')=='PASS' and [row.get('profiles') for row in rows]==[1,5,10,25,50]
                 and all(row.get('result')=='PASS' and 0<=row.get('control_latency_p95_seconds',math.inf)<=3 for row in rows)
                 and soak.get('platform')=='linux' and soak.get('result')=='PASS' and soak.get('actual_seconds',0)>=1800
                 and soak.get('restart_count')==2 and soak.get('api_429_injected',0)>0 and soak.get('sqlite_integrity')=='PASS'
                 and soak.get('final_readiness')=='READY' and soak.get('final_inbox')==0 and soak.get('final_scheduler_liveness') is True
                 and bool(samples) and all(row.get('scheduler_liveness') is True for row in samples))
    gates = {
        'memory_compatibility':status(candidate and baseline,compatible),
        'nlp_quality':status(nlp,exact(nlp) and nlp.get('quality_gate')=='PASS'
                             and thresholds(nlp.get('metrics',{}),.95,.90,.01,'false_positive_rate')),
        'memory_acceptance':status(fresh,exact(fresh) and fresh.get('quality_gate')=='PASS'
                                   and fresh.get('corpus_sha256')==MEMORY_ACCEPTANCE_SHA
                                   and fresh.get('independent_of_tuning') is True
                                   and thresholds(fresh.get('metrics',{}),.95,.90,.01,'false_positive_rate')),
        'memory_narration':status(all(narration.values()),all(narration_ok(key, report) for key,report in narration.items())),
        'deep_search_quality':status(search,exact(search) and search.get('quality_gate')=='PASS'
                                     and search.get('evaluation')=='hybrid_runtime_v1'
                                     and search.get('corpus_sha256')==SEARCH_RANKED_SHA and ranked_ok
                                     and thresholds(search.get('pair_results',{}).get('test',{}),.95,.85,.05,'hard_negative_false_positive')
                                     and thresholds(hybrid,.95,.85,.05,'hard_negative_false_positive')),
        'cross_message_quality':status(context,context_ok),
        'linux_release':status(linux,linux_ok),
        'resource_profile':status(resource,resource_ok),
    }
    if next_release:
        audit = load("memory-v5.json")
        checks = audit.get("checks", [])
        valid = (audit.get("source_commit") == commit and audit.get("working_tree_dirty") is False
                 and audit.get("corpus_sha256") == "4b4531f4fb169b40800dee040e72df83ad98a1b67c77a65c38b2cadd686c4c6f"
                 and len(checks) == 110 and [row.get("id") for row in checks] == list(range(110))
                 and all(type(row.get(k)) is bool for row in checks for k in ("expected", "action"))
                 and sum(row["expected"] for row in checks) == 50
                 and all(row.get("assignee") == "owner" for row in checks if row["expected"] and row["action"]))
        if valid:
            tp = sum(row["action"] and row["expected"] for row in checks)
            fp = sum(row["action"] and not row["expected"] for row in checks)
            valid = tp >= 45 and fp / 60 <= .01 and tp / (tp + fp) >= .95
        gates["memory_v5"] = status(audit, valid and audit.get("quality_gate") == "PASS")
        asr=load(LIVE_REPORTS['real_asr'])
        metrics=asr.get('metrics',{})
        def accepted(report, scope):
            return (archive_sha256 is not None and report.get('source_commit')==commit and report.get('archive_sha256')==archive_sha256
                    and report.get('scope')==scope and report.get('result')=='PASS'
                    and report.get('execution')=='LIVE')
        asr_ok=(accepted(asr,'REAL_ASR_PROVIDER') and type(asr.get('cases')) is int and asr['cases']>0
                and thresholds(metrics,.95,.90,.01,'false_positive_rate')
                and all(rate(metrics.get(key)) and metrics[key]>=.95 for key in
                        ('deadline_accuracy','assignee_accuracy','cross_message_accuracy'))
                and all(type(metrics.get(key)) in (float,int) and math.isfinite(metrics[key]) and metrics[key]>=0
                        for key in ('wer','cer','baseline_wer','baseline_cer'))
                and metrics['wer']<=metrics['baseline_wer'] and metrics['cer']<=metrics['baseline_cer'])
        live=load(LIVE_REPORTS['telegram_live'])
        live_ok=(accepted(live,'LIVE_TELEGRAM_IPHONE') and all(live.get('checks',{}).get(key)=='PASS'
                 for key in ('catalog_ids','custom_message','custom_buttons','unicode_fallback','ios_light_dark',
                             'business_updates','account_isolation')))
        backup=load(LIVE_REPORTS['production_backup_restore'])
        backup_ok=(accepted(backup,'PRODUCTION_SNAPSHOT_RESTORE') and backup.get('baseline')==BASELINE_252
                   and bool(re.fullmatch('[a-f0-9]{64}',backup.get('snapshot_sha256','')))
                   and all(backup.get('checks',{}).get(key)=='PASS'
                           for key in ('decrypt','restore','sqlite_integrity','key_validation','isolation')))
        gates.update(real_asr=status(asr,asr_ok),telegram_live=status(live,live_ok),
                     production_backup_restore=status(backup,backup_ok))
    return gates


def verify(policy,envelope,stage,archive,reports,commit,now=None):
    value=envelope['payload'];raw=json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()
    if hashlib.sha256(raw).hexdigest()!=policy.get('approved_evidence_sha256'):raise Rejected('EXTERNAL_OWNER_APPROVAL_REQUIRED')
    current=time.time() if now is None else now
    if not re.fullmatch('[0-9a-f]{40}',commit) or commit not in policy['approved_commits'] or value.get('commit')!=commit:raise Rejected('EXACT_SHA_NOT_APPROVED')
    version=policy.get('release_version','2.5.2 RC')
    if version not in ('2.5.2 RC',VERSION_NEXT) or value.get('release_version','2.5.2 RC')!=version:
        raise Rejected('RELEASE_VERSION_NOT_APPROVED')
    next_release=version==VERSION_NEXT
    production_baseline=BASELINE_252 if next_release else BASELINE
    if policy.get('repository')!=REPOSITORY or value.get('repository')!=REPOSITORY or value.get('baseline')!=production_baseline:raise Rejected('SOURCE_BINDING_INVALID')
    if value.get('deferred')!=({} if next_release else DEFERRED_GATES):raise Rejected('RELEASE_SCOPE_INVALID')
    if not 0<=current-value['created_at']<=policy.get('max_age_seconds',7*86400) or current>=value['expires_at'] or value['expires_at']>value['created_at']+14*86400:raise Rejected('RELEASE_EVIDENCE_EXPIRED')
    required=(PRODUCT_GATES-{'stable_scope'}|{'scope_next','memory_v5'}|LIVE_REPORTS.keys()) if next_release else PRODUCT_GATES
    required=required|set(policy.get('required_gates',[]))
    readiness='READY_TO_DEPLOY' if next_release else 'GO'
    if any(value.get('gates',{}).get(n)!='PASS' for n in required) or value.get('readiness')!=readiness:raise Rejected('PRODUCT_GATES_NOT_PASSED')
    if digest(archive)!=value['archive_sha256']:raise Rejected('ARCHIVE_DIGEST_MISMATCH')
    stage=Path(stage);entries={}
    with zipfile.ZipFile(archive) as z:
        if z.comment.decode('ascii')!=commit or len(z.infolist())>5000:raise Rejected('ARCHIVE_SHA_BINDING')
        total=0
        for member in z.infolist():
            name=safe_name(member.filename.rstrip('/'))
            if member.is_dir():continue
            total+=member.file_size
            if name in entries or total>256*1024**2 or stat.S_ISLNK(member.external_attr>>16):raise Rejected('ARCHIVE_MEMBERS_INVALID')
            entries[name]=hashlib.sha256(z.read(member)).hexdigest()
        if next_release:
            required_files={'voice_normalize.py','tools/fetch_ios_icons_252.py','journal_icons.py','bot_22_experimental.py','memory_v5.py','tools/story_insights.py'}
            if not required_files<=entries.keys() or b'VERSION = "2.5.3 RC"' not in z.read('bot_22_experimental.py'):
                raise Rejected('NEXT_RELEASE_SCOPE_REQUIRED')
        elif not stable_scope(entries,z.read('journal_icons.py') if 'journal_icons.py' in entries else b''):
            raise Rejected('STABLE_VOICE_UNICODE_SCOPE_REQUIRED')
    if entries.get('SHA256SUMS')!=value['manifest_sha256'] or digest(stage/'SHA256SUMS')!=value['manifest_sha256']:raise Rejected('MANIFEST_DIGEST_MISMATCH')
    # Сверяем все файлы git archive, включая workflow; пакет не исполняется.
    for name,checksum in entries.items():
        path=stage/name
        if path.is_symlink() or path.resolve()!=stage.resolve()/name or not path.is_file() or digest(path)!=checksum:raise Rejected('STAGE_BYTES_MISMATCH:'+name)
    manifest={}
    for line in (stage/'SHA256SUMS').read_text(encoding='utf-8').splitlines():
        match=re.fullmatch(r'([0-9a-f]{64})  (.+)',line)
        if not match or match[2] in manifest:raise Rejected('MANIFEST_INVALID')
        manifest[safe_name(match[2])]=match[1]
    expected={n:h for n,h in entries.items() if n not in ('SHA256SUMS','.gitattributes') and not n.startswith('.github/')}
    if manifest!=expected:raise Rejected('MANIFEST_COVERAGE_INVALID')
    for item in stage.rglob('*'):
        if item.is_symlink():raise Rejected('STAGE_SYMLINK')
        if item.is_file() and '__pycache__' not in item.parts and item.relative_to(stage).as_posix() not in entries:raise Rejected('UNLISTED_STAGE_FILE')
    inventory=value.get('reports',{})
    mandatory={'regression.json','baseline.json'}|QUALITY_REPORTS|NATIVE_REPORTS
    if next_release:
        mandatory=mandatory|set(LIVE_REPORTS.values())|{"memory-v5.json"}
    resource=json.loads((Path(reports)/'resource-profile.json').read_bytes())
    if resource.get('enforcement_probe',{}).get('method')=='two_vcpu_capacity_and_positive_control':
        mandatory.add('cpu-positive-control.json')
    if not mandatory<=set(inventory):raise Rejected('REPORTS_MISSING')
    for name,checksum in inventory.items():
        path=Path(reports)/safe_name(name)
        if path.is_symlink() or path.resolve()!=Path(reports).resolve()/name or digest(path)!=checksum:raise Rejected('QA_REPORT_DIGEST_MISMATCH')
    regression=json.loads((Path(reports)/'regression.json').read_bytes())
    if regression.get('source_commit')!=commit or regression.get('working_tree_dirty') or regression.get('result')!='PASS' or regression.get('tests_run',0)<policy.get('minimum_tests',500) or len(regression.get('outcomes',[]))!=regression['tests_run'] or any(v.get('status')!='PASS' for v in regression['outcomes']):raise Rejected('REGRESSION_REPORT_INVALID')
    baseline=json.loads((Path(reports)/'baseline.json').read_bytes())
    if baseline.get('source_commit')!=production_baseline or baseline.get('result')!='PASS' or baseline.get('tests_run',0)<=0 or len(baseline.get('outcomes',[]))!=baseline['tests_run'] or any(v.get('status')!='PASS' for v in baseline['outcomes']):raise Rejected('BASELINE_REPORT_INVALID')
    for gate,result in quality_gates(reports,commit,value['archive_sha256'],next_release=next_release).items():
        if result!='PASS':raise Rejected('QUALITY_GATE_NOT_PASSED:'+gate)
    return dict(result='PASS',mode='LOCAL_VERIFIED',commit=commit,manifest_sha256=value['manifest_sha256'],archive_sha256=value['archive_sha256'],scope=regression.get('scope'),github_actions_required=False)
def main():
    p=argparse.ArgumentParser();p.add_argument('--policy',type=Path,default=Path('/etc/telegram-journal/local-release-policy.json'));p.add_argument('--evidence',type=Path,required=True);p.add_argument('--stage',type=Path,required=True);p.add_argument('--archive',type=Path,required=True);p.add_argument('--reports',type=Path,required=True);p.add_argument('--commit',required=True);a=p.parse_args()
    for bundled in (a.stage,a.reports,a.archive.parent,a.evidence.parent):
        if a.policy.resolve().is_relative_to(bundled.resolve()):raise Rejected('POLICY_MUST_BE_OUTSIDE_BUNDLE')
    protected_tree(a.stage);protected_tree(a.archive.parent)
    protected_tree(Path(__file__).absolute().parent)
    policy=json.loads(protected(a.policy));envelope=json.loads(protected(a.evidence))
    print(json.dumps(verify(policy,envelope,a.stage,a.archive,a.reports,a.commit)))
if __name__=='__main__':
    try:main()
    except Exception as error:print('LOCAL_RELEASE_REJECTED: '+(str(error) if isinstance(error,Rejected) else type(error).__name__));raise SystemExit(2)
