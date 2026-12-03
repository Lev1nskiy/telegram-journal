"""Безопасная диагностика journal-ci: без sudo, секретов и production данных."""
import argparse,json,os,platform,shutil,socket,subprocess,tempfile,time,urllib.request
from pathlib import Path

def memory():
    values={}
    for line in Path('/proc/meminfo').read_text().splitlines():
        key,_,value=line.partition(':')
        if key in ('MemTotal','MemAvailable','SwapTotal','SwapFree'):values[key+'_MiB']=int(value.split()[0])//1024
    return values
def command(args,env=None):
    try:
        r=subprocess.run(args,capture_output=True,text=True,timeout=20,env=env)
        return dict(exit_code=r.returncode,output=(r.stdout+r.stderr).strip()[:1600])
    except (OSError,subprocess.TimeoutExpired) as e:return dict(exit_code=127,error=type(e).__name__)
def user_environment():
    env=os.environ.copy();env['XDG_RUNTIME_DIR']=f'/run/user/{os.getuid()}';env['DBUS_SESSION_BUS_ADDRESS']='unix:path='+env['XDG_RUNTIME_DIR']+'/bus';return env
def trusted_dispatch():
    if os.environ.get('GITHUB_ACTIONS')!='true' or os.environ.get('GITHUB_EVENT_NAME')!='workflow_dispatch' or os.environ.get('GITHUB_REPOSITORY')!='Lev1nskiy/telegram-journal' or os.environ.get('GITHUB_REF')!='refs/heads/release/servercheap-2.5.1.1':raise ValueError('TRUSTED_MANUAL_DISPATCH_REQUIRED')
    if os.getuid()==0:raise ValueError('PERSISTENT_RUNNER_MUST_NOT_BE_ROOT')
def main():
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);a=p.parse_args();trusted_dispatch()
    distro=dict(line.split('=',1) for line in Path('/etc/os-release').read_text().splitlines() if '=' in line);distro={k:v.strip('"') for k,v in distro.items()}
    temporary=Path(os.environ['RUNNER_TEMP']).resolve();temporary.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory(prefix='journal-preflight-',dir=temporary) as folder:
        probe=Path(folder)/'probe';probe.write_text('synthetic');assert probe.read_text()=='synthetic'
    groups=command(['id','-Gn']);sudo=command(['sudo','-n','true'])
    tools={name:shutil.which(name) is not None for name in ('python3','git','systemctl','systemd-run','flock','age','curl','tar','unzip')}
    unit='journal-ci-preflight-'+os.environ['GITHUB_RUN_ID']+'-'+os.environ.get('GITHUB_RUN_ATTEMPT','1')
    code="import json,pathlib; p=next(x.split('::',1)[1] for x in pathlib.Path('/proc/self/cgroup').read_text().splitlines() if x.startswith('0::')); d=pathlib.Path('/sys/fs/cgroup')/p.lstrip('/'); print(json.dumps({n:(d/n).read_text().strip() for n in ('cpu.max','memory.max','memory.swap.max')}))"
    capability=command(['systemd-run','--user','--wait','--pipe','--collect','--unit='+unit,'-p','CPUQuota=200%','-p','MemoryMax=3800M','-p','MemorySwapMax=0','/usr/bin/python3','-c',code],user_environment())
    limits=None
    if capability['exit_code']==0:
        try:
            limits=json.loads(next(v for v in capability['output'].splitlines() if v.startswith('{')))
            quota,period=limits['cpu.max'].split();assert quota!='max' and int(quota)<=2*int(period) and limits['memory.max']!='max' and int(limits['memory.max'])<=3800*1024**2 and limits['memory.swap.max']=='0'
        except (ValueError,AssertionError,StopIteration,KeyError):limits=None
    network={}
    for host,path in [('github.com','/'),('api.github.com','/'),('pypi.org','/simple/'),('huggingface.co','/')]:
        try:
            with urllib.request.urlopen(urllib.request.Request('https://'+host+path,method='HEAD',headers={'User-Agent':'journal-ci-preflight'}),timeout=15) as response:network[host]=dict(status=response.status,reachable=True)
        except Exception as e:network[host]=dict(reachable=False,error=type(e).__name__)
    mem=memory();disk=shutil.disk_usage(temporary);privileged_groups=set(groups.get('output','').split())&{'docker','lxd','incus-admin'}
    good=distro.get('ID')=='ubuntu' and distro.get('VERSION_ID')=='24.04' and tools['git'] and os.access(temporary,os.W_OK) and mem['MemAvailable_MiB']>=1024 and disk.free>=5*1024**3 and not privileged_groups and sudo['exit_code']!=0
    report=dict(format=1,result='PASS_NONPRIVILEGED' if good else 'BLOCKED',repository=os.environ['GITHUB_REPOSITORY'],source_commit=os.environ['GITHUB_SHA'],run_id=os.environ['GITHUB_RUN_ID'],runner_name=os.environ.get('RUNNER_NAME'),runner_environment=os.environ.get('RUNNER_ENVIRONMENT'),uid=os.getuid(),hostname=socket.gethostname(),os=distro.get('PRETTY_NAME'),cpu_count=os.cpu_count(),python=platform.python_version(),git=command(['git','--version']),memory=mem,disk_free_bytes=disk.free,tools=tools,passwordless_sudo=sudo['exit_code']==0,privileged_groups=sorted(privileged_groups),user_cgroup_verified=limits is not None,user_cgroup_limits=limits,user_cgroup_probe=capability,production_equivalence_ready=limits is not None and mem['MemAvailable_MiB']>=4300,model_research_ready=limits is not None and mem['MemAvailable_MiB']>=2304,network=network,privileged_installation='NOT_AUTHORIZED_ON_PERSISTENT_RUNNER',secrets_logged=False)
    a.output.parent.mkdir(exist_ok=True,parents=True);a.output.write_bytes((json.dumps(report,ensure_ascii=False,indent=2)+'\n').encode());print(json.dumps(report,ensure_ascii=False));raise SystemExit(not good)
if __name__=='__main__':main()
