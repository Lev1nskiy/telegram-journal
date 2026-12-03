"""Проверка kernel cgroup v2 и фактического throttling, без sudo и OOM VM."""
import json,subprocess,sys,time
from pathlib import Path

def validate(limits):
    quota,period=limits['cpu.max'].split()
    if quota=='max' or int(quota)!=2*int(period) or limits['memory.max']!=str(3800*1024**2) or limits['memory.swap.max']!='0':
        raise ValueError('EXACT_PRODUCTION_CGROUP_REQUIRED')

def current():
    relative=next(v.split('::',1)[1] for v in Path('/proc/self/cgroup').read_text().splitlines() if v.startswith('0::'))
    group=Path('/sys/fs/cgroup')/relative.lstrip('/')
    limits={n:(group/n).read_text().strip() for n in ('cpu.max','memory.max','memory.swap.max')}
    validate(limits)
    return group,relative,limits

def counters(group,name):return {k:int(v) for k,v in (line.split() for line in (group/name).read_text().splitlines())}

def probe(output):
    group,relative,limits=current();before=counters(group,'cpu.stat');started=time.monotonic()
    # Четыре конкурирующих CPU worker на VM с шестью vCPU должны ограничиться двумя.
    code='import time; end=time.monotonic()+8\nwhile time.monotonic()<end: pass'
    children=[]
    try:
        children=[subprocess.Popen([sys.executable,'-c',code]) for _ in range(4)]
        for child in children:
            if child.wait(timeout=20)!=0:raise ValueError('CPU_PROBE_CHILD_FAILED')
    finally:
        for child in children:
            if child.poll() is None:child.kill();child.wait()
    seconds=time.monotonic()-started;after=counters(group,'cpu.stat')
    cores=(after['usage_usec']-before['usage_usec'])/1e6/seconds
    throttled=after['nr_throttled']-before['nr_throttled']
    if cores>2.25 or throttled<=0:raise ValueError('CPU_QUOTA_NOT_OBSERVED')
    payload=bytearray(128*1024**2)
    for offset in range(0,len(payload),4096):payload[offset]=1
    swap=int((group/'memory.swap.current').read_text());events=counters(group,'memory.events')
    if swap!=0 or events.get('oom',0) or events.get('oom_kill',0):raise ValueError('MEMORY_CGROUP_VIOLATION')
    report=dict(result='PASS',cgroup=relative,limits=limits,seconds=seconds,observed_cpu_cores=cores,throttled_periods=throttled,memory_current_bytes=int((group/'memory.current').read_text()),memory_swap_current_bytes=swap,memory_events=events,meaning='Kernel limits and CPU enforcement verified; no intentional OOM test')
    Path(output).write_bytes((json.dumps(report,indent=2)+'\n').encode());return report

if __name__=='__main__':probe(sys.argv[1])
