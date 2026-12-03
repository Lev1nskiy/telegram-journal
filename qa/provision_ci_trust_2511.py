"""Только одноразовый Ubuntu runner: независимый онлайн trust setup для QA.

Не является production bootstrap; на VPS политика устанавливается владельцем
после независимой сверки workflow/producer hashes, см. DEPLOYMENT_EVIDENCE_TRUST.
"""
import hashlib,json,os,subprocess,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from ops.ci_evidence import GitHub

def provision(source,stage,commit,run_id,systemd_id=None):
    if os.geteuid()!=0 or os.environ.get('GITHUB_ACTIONS')!='true' or os.environ.get('RUNNER_ENVIRONMENT')!='github-hosted':raise ValueError('DISPOSABLE_QA_REQUIRED')
    api=GitHub('Lev1nskiy/telegram-journal',os.environ['GITHUB_TOKEN'])
    run=api.request(f'/actions/runs/{run_id}');workflow='.github/workflows/qa-2511.yml'
    if run['head_sha']!=commit or run['status']!='completed' or run['conclusion']!='success':raise ValueError('BASE_QA_NOT_COMPLETE')
    artifacts=api.request(f'/actions/runs/{run_id}/artifacts?per_page=100')['artifacts'];artifact=next(v for v in artifacts if v['name']=='qa-251-candidate')
    policy=dict(format=1,repository='Lev1nskiy/telegram-journal',repository_id=run['repository']['id'],baseline='8e2b0a05ad1534a458f28e1da5236ced8a5c69fd',profile='BASELINE_STAND',branch='release/servercheap-2.5.1.1',workflow_id=run['workflow_id'],workflow_path=workflow,workflow_sha256=hashlib.sha256((source/workflow).read_bytes()).hexdigest(),required_jobs=['scope','regression (baseline)','regression (candidate)','integration','llm-isolation'],artifact_name='qa-251-candidate',minimum_tests=549,producer_sha256={name:hashlib.sha256((source/name).read_bytes()).hexdigest() for name in ('qa/report_suite_2451.py','qa/soak_incident_2503.py','tools/release_manifest.py')})
    evidence=dict(repository=policy['repository'],baseline=policy['baseline'],profile=policy['profile'],commit=commit,manifest_sha256=hashlib.sha256((stage/'SHA256SUMS').read_bytes()).hexdigest(),run_id=int(run_id),artifact_id=artifact['id'])
    policy['execution']={'kind':'github-hosted'}
    if systemd_id:
        extra=api.request(f'/actions/runs/{systemd_id}');path='.github/workflows/systemd-2511.yml'
        report=next(v for v in api.request(f'/actions/runs/{systemd_id}/artifacts?per_page=100')['artifacts'] if v['name']=='systemd-2511')
        policy['additional_workflows']=[dict(id=extra['workflow_id'],path=path,sha256=hashlib.sha256((source/path).read_bytes()).hexdigest(),jobs=['systemd'],artifact_name='systemd-2511',checks=['real_install','real_rollback','real_reupgrade','real_service_backup_decrypt_restore'])]
        evidence['additional_runs']={path:dict(run_id=int(systemd_id),artifact_id=report['id'])}
    target=Path('/etc/telegram-journal');target.mkdir(mode=0o700,exist_ok=True)
    for name,data in [('ci-trust.json',json.dumps(policy).encode()),('ci-evidence.json',json.dumps(evidence).encode()),('github-actions.token',os.environ['GITHUB_TOKEN'].encode())]:
        path=target/name;path.write_bytes(data);path.chmod(0o600)
    env={**os.environ,'JOURNAL_DEPLOYMENT_ENVIRONMENT':'test'}
    subprocess.run(['/usr/bin/python3','-I',str(stage/'ops/ci_evidence.py'),'--stage',str(stage),'--commit',commit,'--evidence',str(target/'ci-evidence.json')],env=env,check=True)
    return target/'ci-evidence.json'
