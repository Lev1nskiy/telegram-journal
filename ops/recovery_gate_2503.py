"""Gate V4: operational DEGRADED отдельно от полного восстановления."""
import argparse
import json
import os
from pathlib import Path
import sqlite3
import stat
import subprocess
import time


def qualifies(h,now):
    r=h.get('recovery',{});cp=h.get('control_plane',{})
    return bool(h.get('health_version')==4 and 0<=now-h.get('at',0)<10
        and 0<=now-h.get('heartbeat',0)<10 and h.get('scheduler_liveness')
        and h.get('healthy') and h.get('safe_operational')
        and 0<=now-r.get('canary_at',0)<10 and 0<=now-h.get('pipeline_probe_at',0)<10
        and 0<=now-cp.get('probe_at',0)<10
        and (not r.get('remaining') or r.get('progressing') or r.get('isolated'))
        and h.get('state') in ('HEALTHY','RECOVERING','DEGRADED'))


def gate(app,unit,window=180,stable=15):
    def prop(name):
        return subprocess.check_output(['systemctl','show',unit,'-p',name,'--value'],text=True).strip()
    pid=prop('MainPID');restarts=prop('NRestarts');start=time.monotonic();good_since=None;last={}
    if pid=='0':raise ValueError('START_FAILED')
    while time.monotonic()-start<window:
        if prop('MainPID')!=pid or prop('NRestarts')!=restarts or prop('ActiveState')!='active':
            raise ValueError('PID_OR_RESTART_CHANGED')
        try:
            fd=os.open(app/'.journal-health.json',os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
            with os.fdopen(fd,'rb') as stream:
                info=os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_size>32768:raise ValueError('INVALID_HEALTH_FILE')
                h=json.loads(stream.read(32769))
        except FileNotFoundError:
            good_since=None;time.sleep(1);continue
        last={k:h.get(k) for k in ('state','reasons','readiness','recovery','control_plane','pipeline_probe_at')}
        good=qualifies(h,time.time())
        good_since=(good_since or time.monotonic()) if good else None
        if good_since is not None and time.monotonic()-good_since>=stable:
            for path in [*app.glob('journal-*.sqlite3'),*app.glob('accounts-*/journal-*.sqlite3')]:
                if path.is_symlink():raise ValueError('UNSAFE_DATABASE_PATH')
                with sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True) as db:
                    if db.execute('PRAGMA quick_check').fetchone()!=('ok',):raise ValueError('SQLITE_INTEGRITY_FAILED')
            full=h['state']=='HEALTHY' and h.get('readiness')=='READY' and not h.get('reasons')
            return {'result':'PASS','fully_recovered':full,'stable_seconds':time.monotonic()-good_since,
                    **last,'announcement':'OWNER_CONFIRMATION_REQUIRED',
                    'operator_action':'Проверить /version, /runtime_status, /help; при DEGRADED исследовать fenced события без повторной отправки.'}
        time.sleep(1)
    return {'result':'FAIL','reason':'RECOVERY_WINDOW_EXHAUSTED','last':last,
            'operator_action':'Служба будет остановлена установщиком. Сохранить отчёт, backup и исходные ключи; автоматический rollback запрещён.'}


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--app',type=Path,required=True);p.add_argument('--unit',required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    try:report=gate(a.app,a.unit)
    except Exception as error:report={'result':'FAIL','reason':str(error) if isinstance(error,ValueError) else type(error).__name__}
    a.output.write_text(json.dumps(report,ensure_ascii=False),encoding='utf-8');print(json.dumps(report,ensure_ascii=False));raise SystemExit(report['result']!='PASS')
