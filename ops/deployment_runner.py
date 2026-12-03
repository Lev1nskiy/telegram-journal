"""Защищённый журнал, heartbeat и исходный exit code ручного установщика."""
import json,os,queue,re,signal,stat,subprocess,sys,threading,time,uuid
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ops.deployment_status import ROOT,DISPLAY_ROOT,process_start

def trusted_directory(path):
    for item in (*reversed(path.absolute().parents),path.absolute()):
        info=item.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid!=0 or info.st_mode&0o022:raise ValueError('UNTRUSTED_LOG_DIRECTORY')
def atomic(path,value):
    temporary=path.with_name('.'+path.name+'.'+str(uuid.uuid4())+'.pending')
    with temporary.open('x',encoding='utf-8') as stream:json.dump(value,stream,ensure_ascii=False);stream.flush();os.fsync(stream.fileno())
    temporary.chmod(0o600);os.replace(temporary,path)
def log_alias():
    # Не меняем права системного /var/log. Работаем через проверенный dir fd:
    # rename записи в shared parent не перенаправит root writer в чужой путь.
    parent=DISPLAY_ROOT.parent
    try:parent.mkdir(mode=0o700)
    except FileExistsError:pass
    fd=os.open(parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        info=os.fstat(fd)
        if info.st_uid!=0 or info.st_mode&0o022:raise ValueError('UNTRUSTED_LOG_ALIAS')
        try:
            entry=os.stat('deployments',dir_fd=fd,follow_symlinks=False)
            if not stat.S_ISLNK(entry.st_mode) or entry.st_uid!=0 or os.readlink('deployments',dir_fd=fd)!=str(ROOT):raise ValueError('LOG_ALIAS_ALREADY_OCCUPIED')
        except FileNotFoundError:os.symlink(str(ROOT),'deployments',dir_fd=fd)
    finally:os.close(fd)
def main():
    if os.geteuid()!=0:raise ValueError('ROOT_REQUIRED')
    os.umask(0o077)
    trusted_directory(ROOT.parent);ROOT.mkdir(mode=0o700,exist_ok=True);trusted_directory(ROOT);log_alias()
    attempt=str(uuid.uuid4());folder=ROOT/attempt;folder.mkdir(mode=0o700)
    start=time.time();args=sys.argv[1:];commit=args[1] if len(args)>1 and re.fullmatch('[0-9a-f]{40}',args[1]) else 'rollback'
    value=dict(format=1,attempt=attempt,commit=commit,mode='FULL_LOCAL',pid=os.getpid(),process_start=process_start(os.getpid()),started_at=start,heartbeat=start,phase='preflight',phase_started_at=start,result='RUNNING',exit_code=None,diagnostic_log=str(folder/'diagnostic.log'),log_alias=str(DISPLAY_ROOT/attempt),rollback='NOT_REQUESTED')
    atomic(folder/'status.json',value);atomic(ROOT/'latest.json',dict(attempt=attempt))
    print(f"Установка: {attempt} · {commit[:12]}\nСтатус из второй SSH-сессии: sudo /usr/bin/python3 {Path(__file__).with_name('deployment_status.py')} --json",flush=True)
    env={**os.environ,'JOURNAL_INSTALL_CHILD':'1','JOURNAL_DEPLOYMENT_ATTEMPT':attempt}
    child=subprocess.Popen(['/bin/bash',str(Path(__file__).with_name('install_candidate.sh')),*args],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,errors='replace',env=env,start_new_session=True)
    value['child_pid']=child.pid;value['child_start']=process_start(child.pid);events=queue.Queue();durations={}
    def reader():
        for line in child.stdout:events.put(line)
        events.put(None)
    threading.Thread(target=reader,daemon=True).start()
    def forward(signum,frame):
        if child.poll() is None:os.killpg(child.pid,signum)
    signal.signal(signal.SIGTERM,forward);signal.signal(signal.SIGINT,forward)
    last=start;done=False
    with (folder/'diagnostic.log').open('x',encoding='utf-8') as diagnostic,(folder/'operator.log').open('x',encoding='utf-8') as operator:
        while not done:
            try:line=events.get(timeout=.5)
            except queue.Empty:line=''
            now=time.time()
            if line is None:done=True
            elif line:
                # Не пишем argv, окружение и содержимое токенов. Детальный вывод
                # существующих helpers доступен только root; пользовательские тексты не выводятся.
                diagnostic.write(line);diagnostic.flush()
                if line.startswith('JOURNAL_PHASE:'):
                    durations[value['phase']]=durations.get(value['phase'],0)+now-value['phase_started_at'];value.update(phase=line.strip().split(':',1)[1],phase_started_at=now)
                    message=f"Этап: {value['phase']} · прошло {now-start:.0f} с"
                    print(message,flush=True);operator.write(message+'\n');operator.flush()
                elif line.startswith('JOURNAL_MODE:'):value['mode']=line.strip().split(':',1)[1]
                elif line.startswith('JOURNAL_TESTS:'):
                    counts=re.fullmatch(r'JOURNAL_TESTS:(\d+)/(\d+)\s*',line)
                    if counts:
                        value['tests_completed']=int(counts[1]);value['tests_total']=int(counts[2])
                        message=f'Проверки: {counts[1]} из {counts[2]} · прошло {now-start:.0f} с'
                        print(message,flush=True);operator.write(message+'\n');operator.flush()
                elif line.startswith('AVAILABLE_DEGRADED:'):value['degraded']=True
                elif line.startswith('JOURNAL_BACKUP_VERIFIED:'):
                    backup=re.fullmatch(r'JOURNAL_BACKUP_VERIFIED:(/var/backups/telegram-journal/application-[0-9]{8}T[0-9]{6}\.[0-9]{6}Z\.tar\.gz\.age)',line.rstrip('\n'))
                    if backup:
                        value['verified_backup']=backup[1]
                        operator.write('Резервная копия проверена по SHA-256.\n')
                        operator.flush()
                elif line.startswith('DEPLOYMENT_VERIFIED:'):value['receipt_id']=line.strip().split(':',1)[1].strip()
                elif line.startswith('CI_EVIDENCE_REJECTED:') or line.startswith('Installer failed:') or 'RECOVERY_GATE_FAILED' in line:
                    print(line.strip(),flush=True);operator.write(line);operator.flush()
                elif line.startswith('Code rollback directory:'):value['rollback_directory']=line.strip().split(':',1)[1].strip()
            if now-last>=10 or done:
                value['heartbeat']=now;value['phase_durations_seconds']=durations;atomic(folder/'status.json',value);last=now
                if not done:print(f"Работает: {value['phase']} · {now-value['phase_started_at']:.0f} с на этапе · всего {now-start:.0f} с",flush=True)
    code=child.wait();code=128-code if code<0 else code;now=time.time();durations[value['phase']]=durations.get(value['phase'],0)+now-value['phase_started_at']
    value.update(finished_at=now,heartbeat=now,result='AVAILABLE_DEGRADED' if code==0 and value.get('degraded') else 'PASS' if code==0 else 'FAIL',exit_code=code,phase_durations_seconds=durations)
    atomic(folder/'status.json',value)
    print(f"Завершено: {value['result']} · код {code} · {now-start:.1f} с · диагностика {folder/'diagnostic.log'}",flush=True)
    raise SystemExit(code)
if __name__=='__main__':main()
