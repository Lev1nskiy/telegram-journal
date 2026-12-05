"""Измерение cgroup v2 и контроль принудительного CPU throttling."""
import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path


def current():
    relative = next(line.split('::', 1)[1] for line in Path('/proc/self/cgroup').read_text().splitlines()
                    if line.startswith('0::'))
    group = Path('/sys/fs/cgroup') / relative.lstrip('/')
    limits = {name: (group / name).read_text().strip() for name in ('cpu.max', 'memory.max', 'memory.swap.max')}
    return group, relative, limits


def quota_ratio(limits):
    quota, period = limits['cpu.max'].split()
    return None if quota == 'max' else int(quota) / int(period)


def validate(limits):
    if quota_ratio(limits) != 2 or limits['memory.max'] != str(3800 * 1024**2) or limits['memory.swap.max'] != '0':
        raise ValueError('EXACT_PRODUCTION_CGROUP_REQUIRED')


def counters(group, name):
    return {key: int(value) for key, value in (line.split() for line in (group / name).read_text().splitlines())}


def cpu_sample(group):
    before = counters(group, 'cpu.stat')
    started = time.monotonic()
    code = 'import time; end=time.monotonic()+8\nwhile time.monotonic()<end: pass'
    children = []
    try:
        children = [subprocess.Popen([sys.executable, '-c', code]) for _ in range(4)]
        for child in children:
            if child.wait(timeout=20) != 0:
                raise ValueError('CPU_PROBE_CHILD_FAILED')
    finally:
        for child in children:
            if child.poll() is None:
                child.kill()
                child.wait()
    seconds = time.monotonic() - started
    after = counters(group, 'cpu.stat')
    return dict(seconds=seconds, observed_cpu_cores=(after['usage_usec'] - before['usage_usec']) / 1e6 / seconds,
                throttled_periods=after['nr_throttled'] - before['nr_throttled'])


def boot_id():
    return Path('/proc/sys/kernel/random/boot_id').read_text().strip()


def write(output, report):
    Path(output).write_bytes((json.dumps(report, indent=2) + '\n').encode())
    return report


def positive_control(output, commit):
    group, relative, limits = current()
    if quota_ratio(limits) != 1 or limits['memory.max'] != str(384 * 1024**2) or limits['memory.swap.max'] != '0':
        raise ValueError('CPU_CONTROL_CGROUP_REQUIRED')
    result = cpu_sample(group)
    if not 0 < result['observed_cpu_cores'] <= 1.15 or result['throttled_periods'] <= 0:
        raise ValueError('CPU_CONTROL_THROTTLING_NOT_OBSERVED')
    return write(output, dict(result='PASS', source_commit=commit, boot_id=boot_id(), cgroup=relative,
                              limits=limits, effective_cpus=len(os.sched_getaffinity(0)), **result))


def probe(output, *, control=None, commit=None):
    group, relative, limits = current()
    validate(limits)
    result = cpu_sample(group)
    cpu_count = os.cpu_count()
    effective_cpus = len(os.sched_getaffinity(0))
    method = 'workload_cgroup_throttling'
    if result['throttled_periods'] <= 0:
        # При равенстве квоты физической ёмкости cgroup может ни разу не
        # исчерпать бюджет. Фактический throttling проверяет отдельный positive
        # control на той же машине, а профиль сохраняет исходные лимиты.
        reference = json.loads(Path(control).read_bytes()) if control else {}
        expected_group = relative.replace('qa-resources-', 'qa-cpu-control-')
        reference_ok = (cpu_count == effective_cpus == 2 and 1.5 <= result['observed_cpu_cores']
                        and expected_group != relative and reference.get('cgroup') == expected_group
                        and reference.get('result') == 'PASS' and reference.get('source_commit') == commit
                        and reference.get('boot_id') == boot_id() and reference.get('effective_cpus') == 2
                        and quota_ratio(reference['limits']) == 1 and reference.get('throttled_periods', 0) > 0
                        and 0 < reference.get('observed_cpu_cores', 0) <= 1.15)
        if not reference_ok:
            raise ValueError('CPU_QUOTA_NOT_OBSERVED')
        method = 'two_vcpu_capacity_and_positive_control'
    if not 0 < result['observed_cpu_cores'] <= 2.25:
        raise ValueError('CPU_QUOTA_EXCEEDED')
    payload = bytearray(128 * 1024**2)
    for offset in range(0, len(payload), 4096):
        payload[offset] = 1
    swap = int((group / 'memory.swap.current').read_text())
    events = counters(group, 'memory.events')
    if swap != 0 or events.get('oom', 0) or events.get('oom_kill', 0):
        raise ValueError('MEMORY_CGROUP_VIOLATION')
    report = dict(result='PASS', cgroup=relative, limits=limits, method=method, boot_id=boot_id(),
                  host_cpus=cpu_count, effective_cpus=effective_cpus, **result,
                  memory_current_bytes=int((group / 'memory.current').read_text()), memory_swap_current_bytes=swap,
                  memory_events=events)
    return write(output, report)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--positive-control', metavar='EXACT_SHA')
    args = parser.parse_args()
    if args.positive_control:
        positive_control(args.output, args.positive_control)
    else:
        probe(args.output)
