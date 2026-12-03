"""Read-only статус попытки установки. Не останавливает и не перезапускает процессы."""
import argparse,json,os,re,time
from pathlib import Path
ROOT=Path('/var/log/telegram-journal/deployments')

def process_start(pid):
    try:return Path(f'/proc/{int(pid)}/stat').read_text().rsplit(')',1)[1].split()[19]
    except (OSError,ValueError,IndexError):return None

def status(root=ROOT,attempt=None):
    if attempt is None:attempt=json.loads((root/'latest.json').read_bytes())['attempt']
    if not re.fullmatch(r'[0-9a-f-]{36}',attempt):raise ValueError('INVALID_ATTEMPT')
    value=json.loads((root/attempt/'status.json').read_bytes())
    value['process_alive']=value.get('process_start') is not None and process_start(value['pid'])==value['process_start']
    value['heartbeat_age_seconds']=max(0,time.time()-value['heartbeat'])
    value['elapsed_seconds']=(value.get('finished_at') or time.time())-value['started_at']
    return value
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--attempt');p.add_argument('--json',action='store_true');a=p.parse_args();v=status(attempt=a.attempt)
    if a.json:print(json.dumps(v,ensure_ascii=False,indent=2))
    else:
        print(f"Попытка {v['attempt']} · {v['commit'][:12]} · {v['mode']}")
        print(f"Этап: {v['phase']} · прошло {v['elapsed_seconds']:.0f} с · heartbeat {v['heartbeat_age_seconds']:.0f} с назад")
        print(f"Процесс: {'работает' if v['process_alive'] else 'завершён'} · результат {v['result']} · код {v.get('exit_code')}")
        print('Диагностика: '+v['diagnostic_log'])
if __name__=='__main__':main()
