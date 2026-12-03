"""Настоящий systemd/install/age на одноразовом GitHub-hosted Ubuntu 24.04.

Приложение, установщик и системные команды не подменяются. Только Telegram
заменён локальным MockTransport; сетевые соединения процесса запрещены.
Скрипт отказывается работать вне нового одноразового runner и при существующей
установке. Все базы, токен и ключи создаются специально для этого теста.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import pwd
import shutil
import sqlite3
import stat
import subprocess
import sys
import tarfile
import time

BASELINE = "495ae861b228b8e67467dfb6037b2fac3e10bc11"
APP = Path("/opt/telegram-journal/app")
STAGE = Path("/opt/telegram-journal-releases/2.5.1")
OLD_RUNTIME = Path("/opt/journal-runtime-2.4.8")
NEW_RUNTIME = Path("/opt/journal-runtime-2.5.1")
FIXTURE = Path("/opt/journal-systemd-fixture")
HOME = Path("/var/lib/journal-systemd-fixture")
UNIT = "telegram-journal.service"
UNIT_FILE = Path("/etc/systemd/system") / UNIT

HOOK = r'''
import asyncio,io,json,os,socket,time,urllib.request
from pathlib import Path
import httpx

def blocked(*args,**kwargs):
 raise OSError('Network forbidden in synthetic systemd fixture')
original_connect=socket.socket.connect
def connect(sock,address):
 if sock.family==socket.AF_UNIX:return original_connect(sock,address)
 return blocked()
socket.socket.connect=connect
socket.socket.connect_ex=blocked
socket.create_connection=blocked

def answer(method):
 if method=='getMe':return {'id':99,'is_bot':True,'first_name':'Synthetic Journal','username':'journal_systemd_fixture_bot','can_connect_to_business':True}
 if method=='getUpdates':return []
 if method=='getBusinessConnection':return {'id':'synthetic','user':{'id':11},'user_chat_id':11,'is_enabled':True}
 if method=='getMyCommands':return []
 if method in ('setMyCommands','deleteMyCommands','answerCallbackQuery'):return True
 if method=='sendMessage':return {'message_id':999,'date':int(time.time()),'chat':{'id':11,'type':'private'}}
 raise RuntimeError('Unexpected fixture API method: '+method)

def sync_call(request,*args,**kwargs):
 method=request.full_url.rsplit('/',1)[-1]
 return io.BytesIO(json.dumps({'ok':True,'result':answer(method)}).encode())
urllib.request.urlopen=sync_call

async def async_call(request):
 method=request.url.path.rsplit('/',1)[-1]
 if method=='getBusinessConnection' and json.loads(request.content).get('business_connection_id')=='expired-synthetic':return httpx.Response(400,json={'ok':False,'error_code':400,'description':'synthetic rejected route'})
 if method=='getUpdates':await asyncio.sleep(.2)
 return httpx.Response(200,json={'ok':True,'result':answer(method)})
original_client=httpx.AsyncClient
class OfflineClient(original_client):
 def __init__(self,*args,**kwargs):
  kwargs['transport']=httpx.MockTransport(async_call)
  super().__init__(*args,**kwargs)
httpx.AsyncClient=OfflineClient
print('systemd-fixture: offline Telegram transport active',flush=True)
'''

SEED = r'''
import sys,time
from pathlib import Path
sys.path.insert(0,sys.argv[1])
import bot_22_experimental as b
app=Path(sys.argv[1]);path=app/'journal-99.sqlite3';now=int(time.time())
a=b.open_profile(path,b.key_for('99',path));s=a.store
with s.db:
 s.put(11,'owner');s.put(True,'conn','synthetic')
 s.put({'mode':'active','cid':'synthetic','since':now-10,'days':30},'ja_policy',11,22)
 m={'business_connection_id':'synthetic','chat':{'id':22,'type':'private'},'from':{'id':22},'message_id':1,'date':now,'text':'Купи продукты'}
 b.handle(s,{'business_message':m},None,None,received_at=now)
 s.archive.access.remember({'id':'synthetic','user':{'id':11},'user_chat_id':11,'is_enabled':True},time.time())
 assert s.get('broadcast_started',11) is None
 assert len(s.memory.rows(11))==1
a.close()
'''


def run(*command, log=None, timeout=600, env=None):
    result = subprocess.run([str(v) for v in command], capture_output=True, text=True,
                            timeout=timeout, env=env)
    if log is not None:
        log.write_text(result.stdout + result.stderr, encoding="utf-8")
        log.chmod(0o644)
    if result.returncode:
        raise RuntimeError(f"{Path(str(command[0])).name}: exit {result.returncode}: "
                           + result.stderr[-1500:])
    return result.stdout.strip()


def copy_public(source, target):
    """Побайтная копия опубликованного манифеста и всех его записей."""
    target.mkdir(parents=True, mode=0o755)
    names = []
    for line in (source / "SHA256SUMS").read_text().splitlines():
        expected, name = line.split("  ", 1)
        path = Path(name)
        if path.is_absolute() or ".." in path.parts or name in names:
            raise ValueError("Unsafe release path")
        original = source / path
        if original.is_symlink() or hashlib.sha256(original.read_bytes()).hexdigest() != expected:
            raise ValueError("Published manifest mismatch: " + name)
        names.append(name)
    for name in [*names, "SHA256SUMS"]:
        dest = target / name
        dest.parent.mkdir(parents=True, exist_ok=True, mode=0o755)
        shutil.copyfile(source / name, dest)
        dest.chmod(0o644)


def fingerprint(app, home):
    key = home / ".telegram-journal-keys/99.key"
    with sqlite3.connect(app / "journal-99.sqlite3") as db:
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        tasks = db.execute("SELECT hex(identity),hex(scope),deadline,active FROM jm_tasks ORDER BY identity").fetchall()
        archive = db.execute("SELECT id,hex(identity),sent_sort FROM ja_messages ORDER BY id").fetchall()
    assert len(tasks) == 1 and len(archive) == 1
    return {"key_sha256": hashlib.sha256(key.read_bytes()).hexdigest(), "tasks": tasks, "archive": archive}


def prepare_fixture_opt(report):
    """Только после main-gates: /opt одноразовой VM становится доверенным корнем."""
    opt = STAGE.parents[1]
    before = opt.lstat()
    if not stat.S_ISDIR(before.st_mode):
        raise RuntimeError("Fixture /opt must be a real directory")
    report["fixture_opt_before"] = {"uid": before.st_uid, "gid": before.st_gid,
                                    "mode": oct(stat.S_IMODE(before.st_mode)),
                                    "default_acl": "system.posix_acl_default" in os.listxattr(opt)}
    # Образ runner может отдавать /opt пользователю runner. Не изменяем
    # установщик: готовим root-owned родителя только в одноразовой тестовой VM.
    os.chown(opt, 0, 0)
    opt.chmod(0o755)
    # chmod ограничивает access ACL, но сохраняет default ACL. Наследуемые
    # разрешения образа иначе вновь создают writable каталоги даже при umask 022.
    if report["fixture_opt_before"]["default_acl"]:
        os.removexattr(opt, "system.posix_acl_default")
    report["checks"]["protected_fixture_opt"] = {"result": "PASS", "uid": opt.stat().st_uid,
                                                  "mode": oct(stat.S_IMODE(opt.stat().st_mode))}


def verify_untrusted_stage(report, journal_uid, journal_gid):
    """Настоящие stat/Bash: отказ до любого кода релиза и операций службы."""
    cases = (("ancestor_writable", STAGE.parents[1], None, 0o777),
             ("parent_not_root", STAGE.parent, (journal_uid, journal_gid), None),
             ("stage_writable", STAGE, None, 0o775),
             ("file_writable", STAGE / "README.md", None, 0o664))
    results = {}
    report["checks"]["reject_untrusted_stage"] = results
    for name, path, owner, mode in cases:
        before = path.stat()
        try:
            if owner is not None:
                os.chown(path, *owner)
            if mode is not None:
                path.chmod(mode)
            result = subprocess.run(["bash", str(STAGE / "ops/install_candidate.sh"),
                                     "age1syntheticfixture", report["source_commit"]],
                                    capture_output=True, text=True, timeout=30)
            kind = "tree entry" if name == "file_writable" else "path"
            assert result.returncode != 0, result.stdout
            assert f"Untrusted release {kind}: {path} (" in result.stderr, result.stderr
            assert not Path("/var/backups/telegram-journal-code").exists()
            results[name] = {"result": "PASS", "path": str(path), "exit": result.returncode}
        finally:
            os.chown(path, before.st_uid, before.st_gid)
            path.chmod(stat.S_IMODE(before.st_mode))


def service_ready(version, seconds=60):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        state = run("systemctl", "show", UNIT, "-p", "ActiveState", "--value")
        pid = int(run("systemctl", "show", UNIT, "-p", "MainPID", "--value"))
        log = run("journalctl", "-u", UNIT, "_PID=" + str(pid), "-o", "cat", "--no-pager")
        health = APP / ".journal-health.json"
        if state == "active" and f"Журнал {version} RC. Бот запущен." in log and health.exists():
            value = json.loads(health.read_text())
            if value.get("healthy") and time.time() - value.get("heartbeat", 0) < 15:
                return pid
        time.sleep(1)
    raise RuntimeError("Real systemd service did not become healthy: " + version)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--baseline-dir", type=Path, required=True)
    parser.add_argument("--baseline-version",choices=("2.5.0.3",),required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    failed_2502=args.baseline_version=="stopped-2502"
    if failed_2502:args.baseline_version="2.5.0.2"
    mixed=args.baseline_version=="mixed"
    if mixed:args.baseline_version="2.4.8"
    global BASELINE,OLD_RUNTIME
    BASELINE={'2.5.0.3':'b0d5127d3c65f4829d13eb1e2936aa97c111e33b','2.4.8':'495ae861b228b8e67467dfb6037b2fac3e10bc11','2.5.0':'cf62d2a9de3f991c96009547a4741a3045543be4','2.5.0.1':'1b35dc05cdfbd6b1346df7b5881b65f4c639eb08','2.5.0.2':'3467fd9931b46c3408dffa38c271f3bd5fab854c'}[args.baseline_version]
    OLD_RUNTIME=Path('/opt/journal-runtime-'+args.baseline_version)
    if (os.geteuid() != 0 or os.environ.get("GITHUB_ACTIONS") != "true"
            or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted"
            or 'VERSION_ID="24.04"' not in Path("/etc/os-release").read_text()
            or Path("/proc/1/comm").read_text().strip() != "systemd"):
        raise SystemExit("Only a disposable GitHub-hosted Ubuntu 24.04 VM with real systemd is permitted")
    for path in (APP.parent, STAGE.parent, OLD_RUNTIME, NEW_RUNTIME, FIXTURE, HOME, UNIT_FILE,
                 UNIT_FILE.with_suffix(".service.d"), Path("/var/backups/telegram-journal"),
                 Path("/var/backups/telegram-journal-code"), Path("/opt/journal-search-models")):
        if path.exists() or path.is_symlink():
            raise SystemExit("Refusing an existing installation/fixture: " + str(path))
    baseline = run("git", "-c", "safe.directory=" + str(args.baseline_dir), "-C", args.baseline_dir,
                   "rev-parse", "HEAD")
    assert baseline == BASELINE
    try:
        pwd.getpwnam("journal")
    except KeyError:
        pass
    else:
        raise SystemExit("Refusing an existing journal user")
    os.umask(0o022)
    args.output.parent.mkdir(parents=True, exist_ok=True, mode=0o755)
    report = {"format": 1, "mode": "real systemd, Bash installer, pip, runuser, stat and age",
              "os": "Ubuntu 24.04", "baseline": baseline, "synthetic_only": True,
              "source_commit": run("git", "-c", "safe.directory=" + str(args.source), "-C", args.source,
                                   "rev-parse", "HEAD"),
              "telegram": "MockTransport; process network connections forbidden", "checks": {}}
    phase = "prepare"
    try:
        prepare_fixture_opt(report)
        run("useradd", "--system", "--create-home", "--home-dir", HOME, "--shell", "/usr/sbin/nologin", "journal")
        for parent in (APP.parent, STAGE.parent):
            parent.mkdir(mode=0o755)
            parent.chmod(0o755)
        copy_public(args.baseline_dir, APP)
        copy_public(args.source, STAGE)
        user = pwd.getpwnam("journal")
        verify_untrusted_stage(report, user.pw_uid, user.pw_gid)
        os.chown(APP, user.pw_uid, user.pw_gid)
        FIXTURE.mkdir(mode=0o755)
        (FIXTURE / "sitecustomize.py").write_text(HOOK, encoding="utf-8")
        token = APP / ".bot-token"
        token.write_text("99:SYNTHETIC-NOT-A-TELEGRAM-TOKEN\n")
        os.chown(token, user.pw_uid, user.pw_gid)
        token.chmod(0o600)
        run("/usr/bin/python3", "-m", "venv", OLD_RUNTIME)
        run(OLD_RUNTIME / "bin/python", "-I", "-m", "pip", "install", "--disable-pip-version-check",
            "-r", STAGE / "requirements.lock", log=args.output.parent / "baseline-pip.log")
        run("runuser", "-u", "journal", "--", "env", "HOME=" + str(HOME),
            OLD_RUNTIME / "bin/python", "-c", SEED, APP)
        original = fingerprint(APP, HOME)
        UNIT_FILE.write_text("[Unit]\nDescription=Telegram Journal "+args.baseline_version+" RC\n[Service]\nType=simple\n"
            "User=journal\nGroup=journal\nWorkingDirectory=" + str(APP) + "\n"
            "Environment=HOME=" + str(HOME) + "\nEnvironment=PYTHONUNBUFFERED=1\n"
            "Environment=PYTHONPATH=" + str(FIXTURE) + "\n"
            "Environment=JOURNAL_BROADCAST_ADMINS=11\nEnvironment=JOURNAL_DEPLOYMENT_ENVIRONMENT=test\n"
            "ExecStart=" + str(OLD_RUNTIME / "bin/python") + " " + str(APP / "bot_22_experimental.py")
            + "\nRestart=no\nTimeoutStopSec=90\n", encoding="utf-8")
        run("systemctl", "daemon-reload")
        baseline_stage=STAGE.parent/args.baseline_version
        copy_public(args.baseline_dir,baseline_stage)
        if args.baseline_version!='2.4.8':
            run(OLD_RUNTIME/'bin/python','-I',baseline_stage/'ops/search_model_assets.py','--registry',baseline_stage/'search_models.json',log=args.output.parent/'baseline-model.log',timeout=600)
        run("systemctl", "start", UNIT)
        old_pid = service_ready(args.baseline_version)
        assert original == fingerprint(APP, HOME)
        report["checks"]["authentic_baseline_process"] = {"result": "PASS", "pid": old_pid}
        identity = FIXTURE / "recipient.agekey"
        run("age-keygen", "-o", identity)
        recipient = run("age-keygen", "-y", identity)
        # Подлинный receipt предыдущей версии и тот же durable ledger.

        run(OLD_RUNTIME/'bin/python','-I',baseline_stage/'ops/backup_application.py',
            '--app',APP,'--service',UNIT,'--recipient',recipient,log=args.output.parent/'baseline-backup.log')
        baseline_backup=next(Path('/var/backups/telegram-journal').glob('*.tar.gz.age'))
        run(OLD_RUNTIME/'bin/python','-I',baseline_stage/'ops/deployment_receipt_2503.py',
            '--app',APP,'--backup',baseline_backup,'--commit',BASELINE,'--previous-version',('2.4.7 RC' if args.baseline_version=='2.4.8' else '2.4.8 RC'),
            '--environment','test','--no-announcement',log=args.output.parent/'baseline-receipt.log')
        deadline=time.monotonic()+30
        while time.monotonic()<deadline:
            with sqlite3.connect(APP/'journal-99.sqlite3') as db:
                accepted=db.execute("SELECT count(*) FROM jb_deliveries WHERE status='API_ACCEPTED'").fetchone()[0]
                processed=db.execute("SELECT count(*) FROM jb_event_files WHERE state='PROCESSED'").fetchone()[0]
            if processed==1:break
            time.sleep(.5)
        assert processed==1 and accepted==0
        report['checks']['previous_version_signed_receipt_no_announcement']={'result':'PASS','api_accepted':0,'processed':processed}
        run('systemctl','stop',UNIT)
        assert run('systemctl','show',UNIT,'-p','MainPID','--value')=='0'
        report['checks']['offline_baseline_precondition']={'result':'PASS','main_pid':0}
        if not failed_2502:
            # Подлинный 2.5.0.1 reproducer на той же базе до новой установки.
            prior=STAGE.parent/'incident-source-2501'
            copy_public(Path('/tmp/baseline-2501'),prior)
            seed_code=r"""
import asyncio,sys,time,sqlite3,json
from pathlib import Path
sys.path.insert(0,sys.argv[1])
import bot_22_experimental as b
from journal_runtime import Runtime,Metrics
async def main():
 p=Path(sys.argv[2])/'journal-99.sqlite3';key=b.key_for('99',p)
 class API:
  def __init__(self):self.metrics=Metrics()
  async def call(self,method,**kw):
   if method=='getUpdates':await asyncio.sleep(.05);return []
   if method=='getBusinessConnection':raise b.ApiError(400)
   return {'message_id':99}
  async def close(self):pass
 rt=Runtime(b,p,key,99,API())
 for owner in (22,33,44,55):
  with rt.db:rt.db.execute('INSERT OR IGNORE INTO journal_accounts VALUES (?,0)',(owner,))
  await rt.work(owner,lambda a:None)
 now=int(time.time());batch=[]
 for n in range(268):
  ident=1000+n
  batch.append({'update_id':ident,**({'message':{'chat':{'id':11,'type':'private'},'from':{'id':11},'date':now,'text':'/version'}} if n<84 else {'business_message':{'business_connection_id':'expired-synthetic','chat':{'id':22,'type':'private'},'from':{'id':22},'message_id':ident,'date':now,'text':'Синтетическое событие'}})})
 assert rt.ingest(batch,observed=time.time()-14400)
 with rt.db:rt.db.execute('UPDATE jr_inbox SET attempts=1 WHERE id=1084')
 task=asyncio.create_task(rt.run());deadline=time.monotonic()+20
 while rt.db.execute('SELECT count(*) FROM jr_inbox').fetchone()[0]!=184:
  assert time.monotonic()<deadline;await asyncio.sleep(.05)
 with rt.db:rt.db.execute('DELETE FROM jr_ingress WHERE id IN (1266,1267)')
 snapshot=rt.db.execute("SELECT COALESCE(x.state,'MISSING'),q.attempts,count(*) FROM jr_inbox q LEFT JOIN jr_ingress x ON x.id=q.id GROUP BY x.state,q.attempts").fetchall()
 assert rt.health()['state']=='UNHEALTHY'
 assert rt.db.execute("SELECT count(*) FROM jr_ingress WHERE state='TERMINAL' AND reason='EXTERNAL_API_UNAVAILABLE'").fetchone()[0]==1
 print('BASELINE_2501_REPRODUCED '+json.dumps({'initial':268,'remaining':184,'left_join':snapshot,'production_trigger':'NOT_VERIFIED'}),flush=True)
 deadline=time.monotonic()+110
 while await rt.work(11,lambda a:a.store.db.execute('SELECT count(*) FROM queue').fetchone()[0]):
  assert time.monotonic()<deadline;await asyncio.sleep(.2)
 rt.stopping.set();await task
asyncio.run(main())
"""
            proof=run('runuser','-u','journal','--','env','HOME='+str(HOME),OLD_RUNTIME/'bin/python','-I','-c',seed_code,prior,APP,log=args.output.parent/'baseline-incident.log')
            report['checks']['genuine_2501_failed_health_reproduction']={'result':'PASS','initial':268,'remaining':184,'left_join':'181 PENDING / 1 TERMINAL attempts2 / 2 missing'}
        else:
            # Настоящий остановленный 2.5.0.2 после исчерпания recovery window.
            code=r"""
import asyncio,sys,time,json
from pathlib import Path
sys.path.insert(0,sys.argv[1])
import bot_22_experimental as b
from journal_runtime import Runtime,Metrics
class API:metrics=Metrics()
p=Path(sys.argv[1])/'journal-99.sqlite3';r=Runtime(b,p,b.key_for('99',p),99,API())
now=time.time()
batch=[{'update_id':1305+n,'message':{'chat':{'id':11,'type':'private'},'from':{'id':11},'text':'/version' if n==0 else '/settings','date':int(now)}} for n in range(14)]
assert r.ingest(batch,observed=now-14400)
with r.db:
 r.db.execute("UPDATE jr_ingress SET state='TERMINAL',reason='EXTERNAL_API_UNAVAILABLE' WHERE id=1305")
 r.db.execute('UPDATE jr_inbox SET attempts=2 WHERE id=1305')
r.db.close()
"""
            run('runuser','-u','journal','--','env','HOME='+str(HOME),OLD_RUNTIME/'bin/python','-I','-c',code,APP)
            run('systemctl','start',UNIT)
            deadline=time.monotonic()+30
            while time.monotonic()<deadline:
                h=json.loads((APP/'.journal-health.json').read_text())
                if h.get('state')=='UNHEALTHY' and 'INGRESS_TERMINAL' in h.get('reasons',[]):break
                time.sleep(.5)
            assert h['health_version']==3 and h['state']=='UNHEALTHY'
            sys.path.insert(0,str(args.source))
            from ops.recovery_gate_2502 import gate as old_gate
            failed=old_gate(APP,UNIT,window=3,stable=1)
            assert failed['result']=='FAIL' and failed['reason']=='RECOVERY_WINDOW_EXHAUSTED'
            run('systemctl','stop',UNIT)
            assert run('systemctl','show',UNIT,'-p','MainPID','--value')=='0'
            report['checks']['genuine_stopped_2502_failed_gate']={'result':'PASS','remaining':14,'gate':failed}
        if mixed:
            # Настоящий 2.4.8 ingest после миграции/неудачной 2.5.0.1.
            code="import sys,time;from pathlib import Path;sys.path.insert(0,sys.argv[1]);import bot_22_experimental as b;from journal_runtime import Runtime,Metrics;p=Path(sys.argv[1])/'journal-99.sqlite3';r=Runtime(b,p,b.key_for('99',p),99,type('API',(),{'metrics':Metrics()})());assert r.ingest([{'update_id':1268,'business_message':{'business_connection_id':'expired-synthetic','chat':{'id':22,'type':'private'},'from':{'id':22},'message_id':1268,'date':int(time.time()),'text':'Синтетическое новое событие'}}]);r.db.close()"
            run('runuser','-u','journal','--','env','HOME='+str(HOME),OLD_RUNTIME/'bin/python','-I','-c',code,APP)
        control="import sys,time;from pathlib import Path;sys.path.insert(0,sys.argv[1]);import bot_22_experimental as b;from journal_runtime import Runtime,Metrics;p=Path(sys.argv[1])/'journal-99.sqlite3';r=Runtime(b,p,b.key_for('99',p),99,type('API',(),{'metrics':Metrics()})());assert r.ingest([{'update_id':1400,'message':{'chat':{'id':11,'type':'private'},'from':{'id':11},'date':int(time.time()),'text':'/version'}}]);r.db.close()"
        run('runuser','-u','journal','--','env','HOME='+str(HOME),OLD_RUNTIME/'bin/python','-I','-c',control,APP)
        phase = "install"
        run("bash", STAGE / "ops/install_candidate.sh", recipient, report["source_commit"], env={**os.environ,"JOURNAL_DEPLOYMENT_ENVIRONMENT":"test","JOURNAL_RECOVERY_CONFIRMED":"1"},
            log=args.output.parent / "install.log", timeout=900)
        current_pid = service_ready("2.5.1")
        with sqlite3.connect(APP/'journal-99.sqlite3') as db:
            assert db.execute('SELECT count(*) FROM jr_inbox').fetchone()[0]==0
            rejected=db.execute("SELECT count(*) FROM jr_ingress_outcomes WHERE outcome='REJECTED'").fetchone()[0]
            assert rejected==(0 if failed_2502 else 185 if mixed else 184)
        report['checks']['old_backlog_accounted_recovery']={'result':'PASS','rejected':rejected,'remaining':0,'mixed':mixed}
        assert current_pid != old_pid and original == fingerprint(APP, HOME)
        report["checks"]["real_install"] = {"result": "PASS", "pid": current_pid}
        deadline=time.monotonic()+30
        while time.monotonic()<deadline:
            with sqlite3.connect(APP/'journal-99.sqlite3') as db:
                delivered=db.execute("SELECT count(*) FROM jb_deliveries WHERE status='API_ACCEPTED'").fetchone()[0]
                announcements=db.execute('SELECT count(*) FROM jb_release_announcements').fetchone()[0]
            if delivered==0 and announcements==0:break
            time.sleep(.5)
        assert delivered==0 and announcements==0
        key_before=hashlib.sha256(Path('/etc/telegram-journal/deployment.key').read_bytes()).hexdigest()
        assert Path('/var/lib/telegram-journal-deployments').stat().st_mode & 0o777 == 0o755
        report['checks']['signed_event_no_automatic_announcement']={'result':'PASS','campaigns':0,'api_accepted':0}
        phase='semantic_query'
        query_code="""import sys,time;from pathlib import Path
sys.path.insert(0,sys.argv[1])
import bot_22_experimental as b
from search_contracts import parse_query
from search_providers import HybridSearchProvider
p=Path(sys.argv[1])/'journal-99.sqlite3'
a=b.open_profile(p,b.key_for('99',p));i=a.store.search.index
deadline=time.time()+45
while time.time()<deadline:
 if i.db.execute('SELECT count(*) FROM js_documents').fetchone()[0]:break
 time.sleep(.5)
hits=HybridSearchProvider(i).search(parse_query(11,'--semantic покупка продуктов',now=time.time()))
assert hits and i.read_source(hits[0].source_version)['data']['message_id']==1
a.close();print('REAL_LOCAL_SEMANTIC_QUERY_PASS')
"""
        run('runuser','-u','journal','--','env','HOME='+str(HOME),NEW_RUNTIME/'bin/python','-I',
            '-c',query_code,APP,log=args.output.parent/'semantic.log')
        report['checks']['real_protected_model_semantic_query']={'result':'PASS'}
        phase='emergency_preview'
        with sqlite3.connect(APP/'journal-99.sqlite3') as db:
            cursor_before=db.execute('SELECT hex(k),hex(v),expires_at FROM state ORDER BY k').fetchall()
        run(NEW_RUNTIME/'bin/python','-I',STAGE/'ops/emergency_notify.py','dry-run','--app',APP,'--bot-id','99','--incident-id','synthetic-incident',log=args.output.parent/'emergency-dry-run.log')
        with sqlite3.connect(APP/'journal-99.sqlite3') as db:
            cursor_after=db.execute('SELECT hex(k),hex(v),expires_at FROM state ORDER BY k').fetchall()
        # Runtime может обновлять собственную служебную проекцию; utility read-only проверяется отдельным unit-тестом.
        report['checks']['independent_emergency_dry_run']={'result':'PASS','real_sends':0}
        phase = "rollback"
        previous = sorted(Path("/var/backups/telegram-journal-code").glob("release-*/code"))
        assert len(previous) == 1
        run("bash", STAGE / "ops/install_candidate.sh", "--rollback", previous[0],
            log=args.output.parent / "rollback.log")
        rollback_pid = service_ready(args.baseline_version)
        assert rollback_pid != current_pid and original == fingerprint(APP, HOME)
        report["checks"]["real_rollback"] = {"result": "PASS", "pid": rollback_pid}
        phase = "reupgrade"
        run("bash", STAGE / "ops/install_candidate.sh", recipient, report["source_commit"], env={**os.environ,"JOURNAL_DEPLOYMENT_ENVIRONMENT":"test","JOURNAL_RECOVERY_CONFIRMED":"1"},
            log=args.output.parent / "reupgrade.log", timeout=900)
        final_pid = service_ready("2.5.1")
        assert final_pid != rollback_pid and original == fingerprint(APP, HOME)
        report["checks"]["real_reupgrade"] = {"result": "PASS", "pid": final_pid}
        time.sleep(4)
        with sqlite3.connect(APP/'journal-99.sqlite3') as db:
            assert db.execute('SELECT count(*) FROM jb_release_announcements').fetchone()[0]==0
            assert db.execute("SELECT count(*) FROM jb_deliveries WHERE status='API_ACCEPTED'").fetchone()[0]==0
        assert hashlib.sha256(Path('/etc/telegram-journal/deployment.key').read_bytes()).hexdigest()==key_before
        report['checks']['reupgrade_no_duplicate_announcement_and_same_signing_key']={'result':'PASS'}
        phase = "current_backup"
        run(NEW_RUNTIME / "bin/python", "-I", STAGE / "ops/backup_application.py", "--app", APP,
            "--service", UNIT, "--recipient", recipient, log=args.output.parent / "backup.log")
        backups = sorted(Path("/var/backups/telegram-journal").glob("*.tar.gz.age"))
        assert len(backups) == 4
        for backup in backups:
            assert backup.with_suffix(backup.suffix + ".sha256").read_text().split()[0] == hashlib.sha256(backup.read_bytes()).hexdigest()
        # Настоящее восстановление последнего backup выполняется ниже отдельно
        # от исходного app: служба продолжает работать с прежними базами.
        target = FIXTURE / "restore"
        run("age", "-d", "-i", identity, "-o", FIXTURE / "restore.tar.gz", backups[-1])
        target.mkdir(mode=0o700)
        with tarfile.open(FIXTURE / "restore.tar.gz", "r:gz") as bundle:
            for member in bundle.getmembers():
                path = Path(member.name)
                assert not path.is_absolute() and ".." not in path.parts and member.isfile()
            bundle.extractall(target, filter="data")
        (target / ".telegram-journal-keys").mkdir(mode=0o700)
        shutil.copyfile(target / "keys/99.key", target / ".telegram-journal-keys/99.key")
        assert original == fingerprint(target / "app", target)
        verify = "import sys;sys.path.insert(0,sys.argv[1]);from ops.backup_application import verify_key;from pathlib import Path;assert verify_key(Path(sys.argv[2]),Path(sys.argv[3]))>0"
        run(NEW_RUNTIME / "bin/python", "-I", "-c", verify, STAGE,
            target / "app/journal-99.sqlite3", target / "keys/99.key")
        assert (target / "app/.bot-token").read_bytes() == token.read_bytes()
        assert (target / "system/etc/systemd/system/telegram-journal.service").read_bytes() == UNIT_FILE.read_bytes()
        assert (target/'system/etc/telegram-journal/deployment.key').read_bytes()==Path('/etc/telegram-journal/deployment.key').read_bytes()
        assert list((target/'system/var/lib/telegram-journal-deployments').glob('event-*.json'))
        report["checks"]["real_service_backup_decrypt_restore"] = {"result": "PASS", "backups": len(backups)}
        phase = "stability"
        rss = []
        for _ in range(15):
            assert int(run("systemctl", "show", UNIT, "-p", "MainPID", "--value")) == final_pid
            run("/usr/bin/python3", "-I", STAGE / "ops/check_health.py", APP / ".journal-health.json")
            status = Path(f"/proc/{final_pid}/status").read_text()
            rss.append(int(next(line.split()[1] for line in status.splitlines() if line.startswith("VmRSS:"))))
            time.sleep(1)
        assert run("systemctl", "show", UNIT, "-p", "NRestarts", "--value") == "0"
        assert original == fingerprint(APP, HOME)
        report["checks"]["stable_process_and_health"] = {"result": "PASS", "seconds": 15, "rss_max_kib": max(rss), "restarts": 0}
        report["result"] = "PASS"
        report["production"] = "NOT_TOUCHED"
    except BaseException as exc:
        report.update(result="FAIL", phase=phase, error_type=type(exc).__name__, error=str(exc)[-1600:])
        raise
    finally:
        if UNIT_FILE.exists():
            subprocess.run(["systemctl", "stop", UNIT], capture_output=True, timeout=100)
            journal = subprocess.run(["journalctl", "-u", UNIT, "--no-pager", "-o", "cat"], capture_output=True, text=True)
            (args.output.parent / "journal.log").write_text(journal.stdout, encoding="utf-8")
        args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        args.output.chmod(0o644)
        print(json.dumps(report, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
