"""Ограниченный recovery gate; только агрегатная диагностика, никаких отправок."""
import argparse,json,os,sqlite3,stat,subprocess,time
from pathlib import Path

def gate(app,unit,window=180,stable=15):
    def prop(name):return subprocess.check_output(['systemctl','show',unit,'-p',name,'--value'],text=True).strip()
    pid=prop('MainPID');restarts=prop('NRestarts');start=time.monotonic();good_since=None;last={}
    if pid=='0':raise ValueError('START_FAILED')
    while time.monotonic()-start<window:
        if prop('MainPID')!=pid or prop('NRestarts')!=restarts or prop('ActiveState')!='active':raise ValueError('PID_OR_RESTART_CHANGED')
        fd=os.open(app/'.journal-health.json',os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        with os.fdopen(fd,'rb') as f:
            info=os.fstat(f.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size>32768:raise ValueError('INVALID_HEALTH_FILE')
            h=json.loads(f.read(32769))
        now=time.time();r=h.get('recovery',{});last={'state':h.get('state'),'reasons':h.get('reasons'),'recovery':r}
        good=(h.get('health_version')==3 and now-h['at']<10 and now-h['heartbeat']<10 and h.get('healthy') and h.get('safe_operational') and now-r.get('canary_at',0)<10 and (not r.get('remaining') or r.get('progressing') or r.get('isolated')))
        good_since=(good_since or time.monotonic()) if good else None
        if good_since is not None and time.monotonic()-good_since>=stable:
            # Проверяем фактические базы, не предполагая ID бота.
            for path in [*app.glob('journal-*.sqlite3'),*app.glob('accounts-*/journal-*.sqlite3')]:
                if path.is_symlink():raise ValueError('UNSAFE_DATABASE_PATH')
                with sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True) as db:
                    if db.execute('PRAGMA quick_check').fetchone()!=('ok',):raise ValueError('SQLITE_INTEGRITY_FAILED')
            return {'result':'PASS','stable_seconds':time.monotonic()-good_since,'state':h['state'],'recovery':r,'announcement':'OWNER_CONFIRMATION_REQUIRED'}
        time.sleep(1)
    return {'result':'FAIL','reason':'RECOVERY_WINDOW_EXHAUSTED','last':last}

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--app',type=Path,required=True);p.add_argument('--unit',required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    try:report=gate(a.app,a.unit)
    except Exception as e:report={'result':'FAIL','reason':str(e) if isinstance(e,ValueError) else type(e).__name__}
    a.output.write_text(json.dumps(report),encoding='utf-8');print(json.dumps(report));raise SystemExit(report['result']!='PASS')
