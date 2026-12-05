"""Единый cgroup для downloads/file cache, всех runtime stages и дочерних процессов."""
import argparse,json,subprocess,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from qa.cgroup_probe_2511 import probe,counters
def main():
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);p.add_argument('--work',type=Path,default=Path('/tmp/search-runtime'));p.add_argument('--cpu-control',type=Path);a=p.parse_args();a.output.mkdir(parents=True,exist_ok=True)
    relative=next(v.split('::',1)[1] for v in Path('/proc/self/cgroup').read_text().splitlines() if v.startswith('0::'))
    group=Path('/sys/fs/cgroup')/relative.lstrip('/')
    limits={name:(group/name).read_text().strip() for name in ('cpu.max','memory.max','memory.swap.max')}
    quota,period=limits['cpu.max'].split()
    if quota=='max' or int(quota)>2*int(period) or limits['memory.max']=='max' or int(limits['memory.max'])>3800*1024**2 or limits['memory.swap.max']!='0':raise ValueError('WHOLE_PROFILE_LIMITS_NOT_ENFORCED')
    report=dict(format=1,result='RUNNING',source_commit=subprocess.check_output(['git','-C',str(ROOT),'rev-parse','HEAD'],text=True).strip(),limits=limits,cgroup=relative,stages=[])
    commands=[['qa/benchmark_search_runtime_250.py','--work',str(a.work),'--output',str(a.output/'concurrency.json')],['qa/profile_matrix_2511.py','--work',str(a.work),'--output',str(a.output/'profiles.json')],['qa/soak_incident_2503.py','--seconds','1800','--work',str(a.work/'soak'),'--output',str(a.output/'soak.json')]]
    try:
        report['enforcement_probe']=probe(a.output/'cgroup-enforcement.json',control=a.cpu_control,commit=report['source_commit'])
        for command in commands:
            start=time.monotonic();print('RESOURCE_STAGE '+command[0],flush=True)
            result=subprocess.run([sys.executable,*command],cwd=ROOT)
            report['stages'].append(dict(script=command[0],exit_code=result.returncode,seconds=time.monotonic()-start))
            if result.returncode:raise RuntimeError('RESOURCE_STAGE_FAILED:'+command[0])
        events=counters(group,'memory.events')
        if events.get('oom',0) or events.get('oom_kill',0) or events.get('high',0) or int((group/'memory.swap.current').read_text())!=0:raise ValueError('RESOURCE_MEMORY_EVENTS_OR_HOST_GUARD')
        report['result']='PASS'
    except BaseException as error:
        report['result']='FAIL';report['error']=str(error);raise
    finally:
        report['memory_peak_bytes']=int((group/'memory.peak').read_text());report['cpu_stat']=(group/'cpu.stat').read_text()
        report['memory_events']=counters(group,'memory.events');report['memory_swap_peak_bytes']=int((group/'memory.swap.peak').read_text()) if (group/'memory.swap.peak').exists() else None
        (a.output/'resource-profile.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())
if __name__=='__main__':main()
