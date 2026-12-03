"""Один bounded self-hosted job; fresh venv, свои temp/caches, отмена process group."""
import argparse,fcntl,hashlib,json,os,shutil,signal,subprocess,sys,tempfile,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from qa.runner_preflight_2511 import trusted_dispatch,memory,user_environment

def run(command,env=None):
    child=subprocess.Popen([str(v) for v in command],env=env,start_new_session=True)
    old={}
    def cancel(signum,frame):
        if child.poll() is None:os.killpg(child.pid,signum)
        try:child.wait(timeout=20)
        except subprocess.TimeoutExpired:os.killpg(child.pid,signal.SIGKILL);child.wait()
        raise SystemExit(128+signum)
    for sig in (signal.SIGTERM,signal.SIGINT):old[sig]=signal.signal(sig,cancel)
    try:
        code=child.wait()
        if code:raise subprocess.CalledProcessError(code,command)
    finally:
        if child.poll() is None:os.killpg(child.pid,signal.SIGTERM)
        for sig,handler in old.items():signal.signal(sig,handler)

def main():
    p=argparse.ArgumentParser();p.add_argument('--mode',choices=('regression','relevance','resource','language'),required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--model',default='qwen35-08-q4');a=p.parse_args();trusted_dispatch()
    if os.environ.get('RUNNER_NAME')!='journal-ci':raise ValueError('EXPECTED_JOURNAL_CI_RUNNER')
    if memory()['MemAvailable_MiB']<(1024 if a.mode=='regression' else 4300):raise ValueError('ACTUAL_AVAILABLE_RAM_INSUFFICIENT')
    temporary=Path(os.environ['RUNNER_TEMP']).resolve();cache=Path.home()/'.cache/telegram-journal-ci';cache.mkdir(parents=True,exist_ok=True,mode=0o700)
    for folder in (cache,temporary):
        if folder.is_symlink() or folder.stat().st_uid!=os.getuid() or shutil.disk_usage(folder).free<5*1024**3:raise ValueError('RUNNER_DIRECTORY_OR_DISK_UNSAFE')
    a.output.mkdir(parents=True,exist_ok=True);start=time.monotonic()
    with (cache/'exclusive.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        with tempfile.TemporaryDirectory(prefix='journal-ci-job-',dir=temporary) as work:
            work=Path(work);venv=work/'venv';run(['/usr/bin/python3','-m','venv',venv]);python=venv/'bin/python'
            env={**os.environ,'PIP_CACHE_DIR':str(cache/'pip'),'JOURNAL_CI_MODEL_CACHE':str(cache/'models'),'OPENBLAS_NUM_THREADS':'1','TOKENIZERS_PARALLELISM':'false'}
            run([python,'-m','pip','install','--disable-pip-version-check','-r',ROOT/'requirements.lock','-r',ROOT/'requirements-research.lock'],env)
            if a.mode=='regression':
                baseline=work/'baseline';run(['git','-C',ROOT,'worktree','add','--detach',baseline,'8e2b0a05ad1534a458f28e1da5236ced8a5c69fd'])
                try:
                    run([python,baseline/'qa/report_suite_2451.py','--output',a.output/'baseline.json'],env)
                    run([python,ROOT/'qa/report_suite_2451.py','--output',a.output/'report.json'],env)
                    run([python,ROOT/'tools/release_manifest.py','verify','--tree','HEAD','--root',ROOT,'--archive'],env)
                    for script,name in [('benchmark_memory_2511.py','memory-candidate.json'),('audit_semantic_2511.py','dataset-semantic-audit.json'),('evaluate_audit_2511.py','natural-language-audit-v2.json')]:run([python,ROOT/'qa'/script,'--output',a.output/name],env)
                    run([python,ROOT/'qa/benchmark_memory_2511.py','--source',baseline,'--output',a.output/'memory-baseline.json'],env)
                finally:subprocess.run(['git','-C',str(ROOT),'worktree','remove','--force',str(baseline)],check=False)
            else:
                env.update({k:v for k,v in user_environment().items() if k in ('XDG_RUNTIME_DIR','DBUS_SESSION_BUS_ADDRESS')})
                unit='journal-ci-'+os.environ['GITHUB_RUN_ID']+'-'+os.environ.get('GITHUB_RUN_ATTEMPT','1')
                commands={'relevance':[python,ROOT/'qa/benchmark_relevance_2511.py','--work',work/'models','--output',a.output/'report.json'],'resource':[python,ROOT/'qa/run_resource_profile_2511.py','--work',work/'resource','--output',a.output],'language':[python,ROOT/'qa/benchmark_language_2511.py','--model',a.model,'--work',work/'language','--output',a.output/'report.json','--samples','24','--contexts','1024','--variants','compact_frame']}
                allow=('GITHUB_ACTIONS','RUNNER_ENVIRONMENT','RUNNER_NAME','GITHUB_REPOSITORY','GITHUB_REF','GITHUB_EVENT_NAME','GITHUB_SHA','GITHUB_RUN_ID','GITHUB_RUN_ATTEMPT','RUNNER_TEMP','JOURNAL_CI_MODEL_CACHE','OPENBLAS_NUM_THREADS','TOKENIZERS_PARALLELISM')
                settings=['--setenv='+key+'='+env[key] for key in allow if key in env]
                try:run(['systemd-run','--user','--wait','--pipe','--collect','--unit='+unit,'--working-directory='+str(ROOT),'-p','CPUQuota=200%','-p','MemoryMax=3800M','-p','MemorySwapMax=0','-p','RuntimeMaxSec=3900','-p','TimeoutStopSec=15','-p','KillMode=control-group',*settings,*commands[a.mode]],env)
                finally:subprocess.run(['systemctl','--user','stop',unit],env=env,capture_output=True)
    report=dict(format=1,execution_kind='self-hosted-persistent-nonprivileged',runner_name=os.environ['RUNNER_NAME'],source_commit=os.environ['GITHUB_SHA'],run_id=os.environ['GITHUB_RUN_ID'],uid=os.getuid(),mode=a.mode,seconds=time.monotonic()-start,production_equivalence=a.mode=='resource',privileged_gates='NOT_RUN',result='PASS_NONPRIVILEGED',dependency_locks={v.name:hashlib.sha256(v.read_bytes()).hexdigest() for v in (ROOT/'requirements.lock',ROOT/'requirements-research.lock')})
    (a.output/'execution.json').write_bytes((json.dumps(report,indent=2)+'\n').encode());print(json.dumps(report))
if __name__=='__main__':main()
