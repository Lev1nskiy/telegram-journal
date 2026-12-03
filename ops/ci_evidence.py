"""Exact-SHA evidence через GitHub HTTPS; trust root хранится ВНЕ релиза.

Соседний JSON с PASS, пересчитанная подпись самим релизом или отсутствие
API-доступа никогда не разрешают VERIFIED_FAST. Токен только root-owned файл.
"""
import argparse,base64,hashlib,io,json,os,re,stat,sys,time,urllib.request,zipfile,tempfile
from datetime import datetime,timezone
from pathlib import Path

class EvidenceError(ValueError):pass

def authorize_disposable(execution,authorization,binding,now=None):
    import base64
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    try:
        value=authorization['payload'];signature=base64.b64decode(authorization['signature'],validate=True)
        key=base64.b64decode(execution['authority_ed25519'],validate=True)
        canonical=json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()
        Ed25519PublicKey.from_public_bytes(key).verify(signature,canonical)
        current=time.time() if now is None else now
        if value.get('purpose')!='DISPOSABLE_CI_ONLY' or not current<value['expires_at']<=current+7200:raise ValueError('expiry')
        if any(value.get(k)!=v for k,v in binding.items()):raise ValueError('binding')
        if value.get('runner_id')!=execution['runner_id'] or value.get('runner_name')!=execution['runner_name'] or value.get('runner_name')=='journal-ci':raise ValueError('runner')
        if value.get('template_sha256') not in execution['allowed_templates'] or not value.get('machine_id') or not value.get('boot_id'):raise ValueError('template')
        return value
    except Exception:raise EvidenceError('DISPOSABLE_OPERATOR_AUTHORIZATION_INVALID') from None

def verify_execution(execution,jobs,profile,authorization=None,binding=None):
    kind=execution.get('kind')
    if kind=='self-hosted-persistent':
        if profile!='NONPRIVILEGED':raise EvidenceError('PERSISTENT_RUNNER_NOT_PRODUCTION_PROOF')
        for job in jobs:
            if job.get('runner_id')!=execution['runner_id'] or job.get('runner_name')!=execution['runner_name'] or not {'self-hosted','Linux','X64','journal-ci'}<=set(job.get('labels',[])):raise EvidenceError('RUNNER_IDENTITY_MISMATCH')
    elif kind=='github-hosted':
        if any('self-hosted' in job.get('labels',[]) or not job.get('runner_name') or not job.get('runner_id') for job in jobs):raise EvidenceError('HOSTED_EXECUTION_IDENTITY_MISMATCH')
    elif kind=='self-hosted-disposable':
        authorize_disposable(execution,authorization,binding or {})
        for job in jobs:
            if job.get('runner_id')!=execution['runner_id'] or job.get('runner_name')!=execution['runner_name'] or not {'self-hosted','Linux','X64','journal-ci-disposable'}<=set(job.get('labels',[])):raise EvidenceError('DISPOSABLE_RUNNER_IDENTITY_MISMATCH')
    else:raise EvidenceError('EXECUTION_TRUST_NOT_CONFIGURED')

def protected(path,private=False):
    path=Path(path).absolute()
    for item in (*reversed(path.parents),path):
        info=item.lstat()
        if stat.S_ISLNK(info.st_mode) or info.st_uid!=0 or info.st_mode&0o022:raise EvidenceError('UNTRUSTED_EVIDENCE_PATH')
    if not stat.S_ISREG(info.st_mode) or private and info.st_mode&0o077:raise EvidenceError('PRIVATE_TOKEN_REQUIRED')
    if info.st_size>1024*1024:raise EvidenceError('EVIDENCE_SIZE')
    return path.read_bytes()

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None

class GitHub:
    def __init__(self,repository,token):
        if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+',repository):raise EvidenceError('REPOSITORY_INVALID')
        self.repository=repository;self.token=token;self.opener=urllib.request.build_opener(NoRedirect)
    def request(self,path):
        if not path.startswith('/') or '..' in path:raise EvidenceError('API_PATH')
        request=urllib.request.Request('https://api.github.com/repos/'+self.repository+path,headers={'Authorization':'Bearer '+self.token,'Accept':'application/vnd.github+json','User-Agent':'telegram-journal-evidence'})
        try:
            with self.opener.open(request,timeout=20) as response:raw=response.read(16*1024**2+1)
        except urllib.error.HTTPError as exc:
            if exc.code!=302:raise EvidenceError('GITHUB_API_UNAVAILABLE') from None
            # Не пересылаем Authorization в хранилище артефактов.
            url=exc.headers.get('Location','');parsed=__import__('urllib.parse',fromlist=['urlparse']).urlparse(url)
            if parsed.scheme!='https' or not parsed.hostname or not parsed.hostname.endswith(('.blob.core.windows.net','.githubusercontent.com')) or parsed.username:raise EvidenceError('ARTIFACT_REDIRECT_REJECTED')
            with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'telegram-journal-evidence'}),timeout=30) as response:raw=response.read(16*1024**2+1)
            if len(raw)>16*1024**2:raise EvidenceError('ARTIFACT_SIZE')
            return raw
        if len(raw)>16*1024**2:raise EvidenceError('API_SIZE')
        return json.loads(raw)

def verify(policy,evidence,commit,manifest_sha256,api,now=None):
    now=time.time() if now is None else now
    if not re.fullmatch('[0-9a-f]{40}',commit) or evidence.get('commit')!=commit:raise EvidenceError('HEAD_MISMATCH')
    if evidence.get('repository')!=policy['repository'] or evidence.get('baseline')!=policy['baseline'] or evidence.get('profile')!=policy['profile']:raise EvidenceError('PROFILE_MISMATCH')
    if evidence.get('manifest_sha256')!=manifest_sha256:raise EvidenceError('MANIFEST_MISMATCH')
    run_id=evidence.get('run_id');artifact_id=evidence.get('artifact_id')
    if type(run_id) is not int or type(artifact_id) is not int:raise EvidenceError('EVIDENCE_REFERENCES')
    run=api.request(f'/actions/runs/{run_id}')
    if run.get('head_sha')!=commit or run.get('repository',{}).get('id')!=policy['repository_id'] or run.get('head_repository',{}).get('id')!=policy['repository_id']:raise EvidenceError('RUN_SOURCE_MISMATCH')
    if run.get('workflow_id')!=policy['workflow_id'] or run.get('path')!=policy['workflow_path'] or run.get('head_branch')!=policy['branch']:raise EvidenceError('WORKFLOW_MISMATCH')
    if run.get('event') not in ('push','workflow_dispatch') or run.get('status')!='completed' or run.get('conclusion')!='success':raise EvidenceError('RUN_NOT_SUCCESS')
    created=datetime.fromisoformat(run['created_at'].replace('Z','+00:00')).timestamp()
    if not 0<=now-created<=policy.get('max_age_seconds',14*86400):raise EvidenceError('EVIDENCE_EXPIRED')
    workflow=api.request('/contents/'+policy['workflow_path']+'?ref='+commit)
    raw=base64.b64decode(workflow['content'],validate=False)
    if hashlib.sha256(raw).hexdigest()!=policy['workflow_sha256']:raise EvidenceError('WORKFLOW_REVISION_MISMATCH')
    for path,digest in policy.get('producer_sha256',{}).items():
        producer=api.request('/contents/'+path+'?ref='+commit)
        if hashlib.sha256(base64.b64decode(producer['content'])).hexdigest()!=digest:raise EvidenceError('EVIDENCE_PRODUCER_MISMATCH')
    jobs=api.request(f'/actions/runs/{run_id}/jobs?per_page=100&filter=latest')
    if jobs.get('total_count',0)>100:raise EvidenceError('JOBS_PAGINATION_REQUIRED')
    by_name={v['name']:v for v in jobs['jobs']}
    for name in policy['required_jobs']:
        job=by_name.get(name)
        if not job or job.get('status')!='completed' or job.get('conclusion')!='success':raise EvidenceError('MANDATORY_JOB_NOT_SUCCESS:'+name)
        if any(v.get('conclusion') in ('failure','cancelled','timed_out','skipped') for v in job.get('steps',[]) if v.get('name') in policy.get('mandatory_steps',[])):raise EvidenceError('MANDATORY_STEP_NOT_SUCCESS')
    if policy.get('execution'):
        verify_execution(policy['execution'],[by_name[n] for n in policy['required_jobs']],policy['profile'],evidence.get('operator_authorization'),dict(repository=policy['repository'],commit=commit,run_id=run_id))
    artifact=api.request(f'/actions/artifacts/{artifact_id}')
    if artifact.get('expired') or artifact.get('name')!=policy['artifact_name'] or artifact.get('workflow_run',{}).get('id')!=run_id or artifact.get('workflow_run',{}).get('head_sha')!=commit:raise EvidenceError('ARTIFACT_SOURCE_MISMATCH')
    digest=artifact.get('digest','')
    if not re.fullmatch('sha256:[0-9a-f]{64}',digest):raise EvidenceError('ARTIFACT_DIGEST_MISSING')
    archive=api.request(f'/actions/artifacts/{artifact_id}/zip')
    if not isinstance(archive,bytes) or hashlib.sha256(archive).hexdigest()!=digest[7:]:raise EvidenceError('ARTIFACT_DIGEST_MISMATCH')
    with zipfile.ZipFile(io.BytesIO(archive)) as stream:
        names=stream.infolist();reports=[v for v in names if v.filename=='report.json']
        if len(names)>128 or len(reports)!=1 or reports[0].file_size>16*1024**2:raise EvidenceError('ARTIFACT_REPORT_INVALID')
        report=json.loads(stream.read(reports[0]))
    if report.get('source_commit')!=commit or report.get('manifest_sha256')!=manifest_sha256 or str(report.get('github_run_id'))!=str(run_id) or report.get('result')!='PASS':raise EvidenceError('REPORT_SOURCE_MISMATCH')
    if report.get('tests_run',0)<policy['minimum_tests'] or report.get('pass')!=report.get('tests_run') or any(report.get(v)!=0 for v in ('fail','errors','skip')):raise EvidenceError('INCOMPLETE_REGRESSION')
    if len(report.get('outcomes',[]))!=report['tests_run'] or any(v.get('status')!='PASS' for v in report['outcomes']):raise EvidenceError('REGRESSION_OUTCOMES_INVALID')
    for required in policy.get('additional_workflows',[]):
        reference=evidence.get('additional_runs',{}).get(required['path'],{})
        extra=api.request(f"/actions/runs/{int(reference.get('run_id',0))}")
        if extra.get('head_sha')!=commit or extra.get('repository',{}).get('id')!=policy['repository_id'] or extra.get('workflow_id')!=required['id'] or extra.get('path')!=required['path'] or extra.get('status')!='completed' or extra.get('conclusion')!='success':raise EvidenceError('SPECIALIZED_RUN_NOT_SUCCESS')
        source=api.request('/contents/'+required['path']+'?ref='+commit)
        if hashlib.sha256(base64.b64decode(source['content'])).hexdigest()!=required['sha256']:raise EvidenceError('SPECIALIZED_WORKFLOW_MISMATCH')
        jobs=api.request(f"/actions/runs/{extra['id']}/jobs?per_page=100&filter=latest")
        if jobs.get('total_count',0)>100 or any(not any(j.get('name')==name and j.get('status')=='completed' and j.get('conclusion')=='success' for j in jobs['jobs']) for name in required['jobs']):raise EvidenceError('SPECIALIZED_JOB_NOT_SUCCESS')
        execution=required.get('execution',policy.get('execution'))
        if execution:
            verify_execution(execution,[j for j in jobs['jobs'] if j['name'] in required['jobs']],policy['profile'],reference.get('operator_authorization'),dict(repository=policy['repository'],commit=commit,run_id=extra['id']))
        artifact=api.request(f"/actions/artifacts/{int(reference.get('artifact_id',0))}")
        if artifact.get('expired') or artifact.get('name')!=required['artifact_name'] or artifact.get('workflow_run',{}).get('id')!=extra['id'] or artifact.get('workflow_run',{}).get('head_sha')!=commit:raise EvidenceError('SPECIALIZED_ARTIFACT_MISMATCH')
        archive=api.request(f"/actions/artifacts/{artifact['id']}/zip")
        if not isinstance(archive,bytes) or 'sha256:'+hashlib.sha256(archive).hexdigest()!=artifact.get('digest'):raise EvidenceError('SPECIALIZED_DIGEST_MISMATCH')
        with zipfile.ZipFile(io.BytesIO(archive)) as bundle:
            selected=[v for v in bundle.infolist() if v.filename=='report.json']
            if len(selected)!=1 or selected[0].file_size>16*1024**2:raise EvidenceError('SPECIALIZED_REPORT_SIZE')
            data=json.loads(bundle.read(selected[0]))
        if data.get('source_commit')!=commit or data.get('result')!='PASS' or any(data.get('checks',{}).get(name,{}).get('result')!='PASS' for name in required['checks']):raise EvidenceError('SPECIALIZED_REPORT_NOT_SUCCESS')
    return dict(format=1,mode='NONPRIVILEGED' if policy['profile']=='NONPRIVILEGED' else 'VERIFIED_FAST',execution=policy.get('execution',{'kind':'LEGACY_UNSPECIFIED'}),commit=commit,baseline=policy['baseline'],profile=policy['profile'],run_id=run_id,artifact_id=artifact_id,artifact_digest=digest,tests_passed=report['pass'],manifest_sha256=manifest_sha256,verified_at=now,expires_at=created+policy.get('max_age_seconds',14*86400),result='PASS')

def main():
    p=argparse.ArgumentParser();p.add_argument('--evidence',type=Path);p.add_argument('--cache-only',action='store_true');p.add_argument('--stage',type=Path,required=True);p.add_argument('--commit',required=True);p.add_argument('--policy',type=Path,default=Path('/etc/telegram-journal/ci-trust.json'));p.add_argument('--token',type=Path,default=Path('/etc/telegram-journal/github-actions.token'));a=p.parse_args()
    if not re.fullmatch('[0-9a-f]{40}',a.commit) or a.cache_only==bool(a.evidence):raise EvidenceError('EVIDENCE_ARGUMENTS')
    raw=protected(a.policy);policy=json.loads(raw);policy_hash=hashlib.sha256(raw).hexdigest();manifest_hash=hashlib.sha256((a.stage/'SHA256SUMS').read_bytes()).hexdigest()
    expected='BASELINE_STAND' if os.environ.get('JOURNAL_DEPLOYMENT_ENVIRONMENT')=='test' else 'BASELINE'
    if policy.get('profile')!=expected:raise EvidenceError('ENVIRONMENT_PROFILE_MISMATCH')
    if policy.get('execution',{}).get('kind') not in ('github-hosted','self-hosted-disposable'):raise EvidenceError('ISOLATED_ADMIN_EVIDENCE_NOT_PROVISIONED')
    if expected=='BASELINE' and not policy.get('additional_workflows'):raise EvidenceError('SPECIALIZED_EVIDENCE_REQUIRED')
    cache=Path('/var/lib/telegram-journal-ci')/(a.commit+'.json')
    if a.cache_only:
        value=json.loads(protected(cache))
        if value.get('policy_sha256')!=policy_hash or value.get('commit')!=a.commit or value.get('manifest_sha256')!=manifest_hash or value.get('result')!='PASS' or value.get('profile')!=policy['profile'] or time.time()>value.get('expires_at',0) or not 0<=time.time()-value['verified_at']<=policy.get('max_age_seconds',14*86400):raise EvidenceError('CACHED_CI_EVIDENCE_INVALID')
        print(json.dumps({**value,'mode':'FULL_LOCAL'}));return
    evidence=json.loads(protected(a.evidence));token=protected(a.token,private=True).decode().strip()
    if not token or '\n' in token:raise EvidenceError('TOKEN_INVALID')
    value=verify(policy,evidence,a.commit,manifest_hash,GitHub(policy['repository'],token));value['policy_sha256']=policy_hash
    # Кэш создаётся лишь после успешной независимой HTTPS-проверки; bundle не
    # может положить его в /var/lib. FULL_LOCAL не заменяет отсутствующий CI.
    cache.parent.mkdir(mode=0o700,exist_ok=True)
    for item in (*reversed(cache.parent.parents),cache.parent):
        info=item.lstat()
        if stat.S_ISLNK(info.st_mode) or info.st_uid!=0 or info.st_mode&0o022:raise EvidenceError('UNTRUSTED_CACHE_DIRECTORY')
    fd,name=tempfile.mkstemp(dir=cache.parent,prefix='.verified-')
    try:
        with os.fdopen(fd,'w') as stream:json.dump(value,stream);stream.flush();os.fsync(stream.fileno())
        os.chmod(name,0o600);os.replace(name,cache)
    finally:Path(name).unlink(missing_ok=True)
    print(json.dumps(value))
if __name__=='__main__':
    try:main()
    except Exception as error:
        print('CI_EVIDENCE_REJECTED: '+(str(error) if isinstance(error,EvidenceError) else type(error).__name__),file=sys.stderr);raise SystemExit(2)
