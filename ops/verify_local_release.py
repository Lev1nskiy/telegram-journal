"""Независимый offline verifier. Устанавливается владельцем ВНЕ релиза.

Не обращается к GitHub, не исполняет код пакета, не изменяет систему.
"""
import argparse,hashlib,json,os,re,stat,time,zipfile
from pathlib import Path,PurePosixPath
REPOSITORY='Lev1nskiy/telegram-journal'
BASELINE='8e2b0a05ad1534a458f28e1da5236ced8a5c69fd'
PRODUCT_GATES={'regression','baseline_regression','manifest','memory_compatibility','nlp_quality','deep_search_quality'}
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
def verify(policy,envelope,stage,archive,reports,commit,now=None):
    value=envelope['payload'];raw=json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()
    if hashlib.sha256(raw).hexdigest()!=policy.get('approved_evidence_sha256'):raise Rejected('EXTERNAL_OWNER_APPROVAL_REQUIRED')
    current=time.time() if now is None else now
    if not re.fullmatch('[0-9a-f]{40}',commit) or commit not in policy['approved_commits'] or value.get('commit')!=commit:raise Rejected('EXACT_SHA_NOT_APPROVED')
    if policy.get('repository')!=REPOSITORY or value.get('repository')!=REPOSITORY or value.get('baseline')!=BASELINE:raise Rejected('SOURCE_BINDING_INVALID')
    if not 0<=current-value['created_at']<=policy.get('max_age_seconds',7*86400) or current>=value['expires_at'] or value['expires_at']>value['created_at']+14*86400:raise Rejected('RELEASE_EVIDENCE_EXPIRED')
    required=PRODUCT_GATES|set(policy.get('required_gates',[]))
    if any(value.get('gates',{}).get(n)!='PASS' for n in required) or value.get('readiness')!='GO':raise Rejected('PRODUCT_GATES_NOT_PASSED')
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
    mandatory={'regression.json','baseline.json','memory-candidate.json','memory-baseline.json','nlp-quality.json','deep-search.json'}
    if not mandatory<=set(inventory):raise Rejected('REPORTS_MISSING')
    for name,checksum in inventory.items():
        path=Path(reports)/safe_name(name)
        if path.is_symlink() or path.resolve()!=Path(reports).resolve()/name or digest(path)!=checksum:raise Rejected('QA_REPORT_DIGEST_MISMATCH')
    regression=json.loads((Path(reports)/'regression.json').read_bytes())
    if regression.get('source_commit')!=commit or regression.get('working_tree_dirty') or regression.get('result')!='PASS' or regression.get('tests_run',0)<policy.get('minimum_tests',500) or len(regression.get('outcomes',[]))!=regression['tests_run'] or any(v.get('status')!='PASS' for v in regression['outcomes']):raise Rejected('REGRESSION_REPORT_INVALID')
    baseline=json.loads((Path(reports)/'baseline.json').read_bytes())
    if baseline.get('source_commit')!=BASELINE or baseline.get('result')!='PASS' or baseline.get('tests_run',0)<=0 or len(baseline.get('outcomes',[]))!=baseline['tests_run'] or any(v.get('status')!='PASS' for v in baseline['outcomes']):raise Rejected('BASELINE_REPORT_INVALID')
    nlp=json.loads((Path(reports)/'nlp-quality.json').read_bytes());metrics=nlp['metrics']
    if nlp.get('quality_gate')!='PASS' or metrics['precision']<.95 or metrics['recall']<.9 or metrics['false_positive_rate']>.01:raise Rejected('NLP_QUALITY_NOT_PASSED')
    search=json.loads((Path(reports)/'deep-search.json').read_bytes());metrics=search['reports']['test']['cross_encoder']
    if search.get('quality_gate')!='PASS' or metrics['precision']<.95 or metrics['recall']<.85 or metrics['hard_negative_false_positive']>.05:raise Rejected('SEARCH_QUALITY_NOT_PASSED')
    candidate=json.loads((Path(reports)/'memory-candidate.json').read_bytes());old=json.loads((Path(reports)/'memory-baseline.json').read_bytes())
    if candidate.get('source_commit')!=commit or old.get('source_commit')!=BASELINE or candidate.get('frozen_251_sha256')!=old.get('frozen_251_sha256') or not candidate.get('frozen_251_sha256') or any(candidate['historical_frozen_metrics'][k]<old['historical_frozen_metrics'][k] for k in ('precision','recall')):raise Rejected('MEMORY_COMPATIBILITY_NOT_PASSED')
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
