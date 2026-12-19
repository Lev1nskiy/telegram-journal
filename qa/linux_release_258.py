"""Isolated Linux lifecycle rehearsal for Telegram Journal 2.5.8 RC.

Runs inside a dedicated transient systemd unit with no network/root capabilities:
baseline 2.5.7.1 RC or 2.5.7 RC install/backup/restore -> 2.5.8 install/migration -> runtime
Health/Recovery Gate -> graceful restart -> crash recovery -> resource/latency
measurement (mock LLM only) -> rollback guard/rollback -> reinstall.  All data
is synthetic; production paths and services are inaccessible by construction.
"""

import argparse
import hashlib
import json
import os
import re
import resource
import shutil
import socket
import sqlite3
import stat
import subprocess
import sys
import tarfile
import time
import zipfile
from contextlib import closing
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
QA_ROOT = Path('/var/lib/telegram-journal-qa')
BASELINE = '45c3d5bffafaefbee632fb11efbd954a876c46f3'  # production 2.5.7.1 RC
OLD_VERSION = '2.5.7.1 RC'
NEW_VERSION = '2.5.8 RC'
FIXTURE = """
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
import bot_22_experimental as bot

mode, version, *keyfile = sys.argv[1:]
if bot.VERSION != version:
    raise RuntimeError('Версия исполняемого кода не совпала')
path = Path.cwd() / 'journal-99.sqlite3'
account = bot.open_profile(path, Path(keyfile[0]).read_bytes() if keyfile else bot.key_for('99', path))
try:
    store = account.store
    if mode == 'seed':
        with store.db:
            store.put(11, 'owner')
            store.put('синтетический контроль', 'qa-preserved')
            now = int(time.time())
            store.archive.access.remember({'id':'synthetic','user':{'id':11},'user_chat_id':11,'is_enabled':True}, now)
            store.put({'mode':'active','cid':'synthetic','since':now-10,'days':30}, 'ja_policy', 11, 22)
            msg = {'business_connection_id':'synthetic','chat':{'id':22,'type':'private'},'from':{'id':22},
                   'message_id':1,'date':now,'text':'Купи продукты'}
            bot.handle(store, {'business_message':msg}, None, None, received_at=now)
            store.db.execute('DELETE FROM queue')
    if store.get('owner') != 11 or store.get('qa-preserved') != 'синтетический контроль':
        raise RuntimeError('Синтетический профиль повреждён')
    if len(store.memory.rows(11)) != 1 or store.db.execute('SELECT count(*) FROM ja_messages').fetchone()[0] != 1:
        raise RuntimeError('Задача или источник потеряны либо продублированы')
    if store.db.execute('PRAGMA integrity_check').fetchone() != ('ok',) or store.db.execute('PRAGMA foreign_key_check').fetchall():
        raise RuntimeError('Нарушена целостность SQLite')
    if bot.VERSION in ('2.5.6.2 RC', '2.5.7 RC', '2.5.7.1 RC', '2.5.8 RC'):
        if store.memory.mode(11) != 'uniform':
            raise RuntimeError('Не uniform режим 2.5.6')
        if not store.db.execute("SELECT 1 FROM jm_meta WHERE name='engine2'").fetchone():
            raise RuntimeError('Миграция 2.5.6 не применилась')
        for table in ('jm_tombstones', 'jm_diagnostics', 'jm_clear_log', 'jm_feedback'):
            if not store.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
                raise RuntimeError('Нет аддитивной таблицы ' + table)
        if len(store.memory.rows(11)) != 1:
            raise RuntimeError('Миграция 2.5.6 не должна очищать старые задачи')
    if bot.VERSION in ('2.5.6.2 RC', '2.5.7 RC', '2.5.7.1 RC', '2.5.8 RC'):
        active = store.memory.active_tasks(11)
        if len(active) != 1 or not active[0].get('body'):
            raise RuntimeError('2.5.6.2 reconciliation потерял или продублировал активную задачу')
        if store.db.execute("SELECT count(*) FROM sqlite_master WHERE type='table' AND name='jm_meta'").fetchone()[0] != 1:
            raise RuntimeError('2.5.6.2 потерял аддитивные таблицы 2.5.6')
finally:
    account.close()
"""
BACKUP = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv.pop(1))
from ops.backup_application import main
home = Path.home()
main(deployment_key=home/'synthetic-deployment.key', deployment_dir=home/'synthetic-receipts')
"""
START = """
from pathlib import Path
import sys
sys.path.insert(0, str(Path.cwd()))
from qa.verify_systemd_2511 import HOOK
transport = HOOK.split('from journal_runtime import Runtime', 1)[0]
exec(transport.replace("if method=='getMyCommands':return []", "if method=='getChatMenuButton':return {'type':'commands'}\\n if method=='getMyCommands':return []"))
import bot_22_experimental
bot_22_experimental.run()
"""
METRICS = """
import json, resource, sys, time
from pathlib import Path
stage, output = sys.argv[1], Path(sys.argv[2])
sys.path.insert(0, stage)
import reminders_engine
from reminders_engine import decide, reset_advisor_cache
from reminders_llm import ProviderAdvisor
import httpx
reset_advisor_cache()
rows = []
corpus = Path(stage) / 'qa' / 'corpus256_final' / 'labeled.jsonl'
if corpus.exists():
    for line in corpus.read_text(encoding='utf-8').splitlines():
        if line.strip():
            rows.append(json.loads(line))
base = 1812522600
latencies = []
decisions = {}
started = time.perf_counter()
for row in rows:
    t0 = time.perf_counter()
    d = decide(row['text'], row['role'], base, 'Europe/Moscow', source_type='text')
    latencies.append((time.perf_counter() - t0) * 1000.0)
    decisions[d.decision] = decisions.get(d.decision, 0) + 1
total = time.perf_counter() - started
lat = sorted(latencies)
def pct(q):
    return round(lat[min(len(lat)-1, max(0, int(round((len(lat)-1)*q))))], 4) if lat else 0.0
rss_engine = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
def handler(request):
    body = json.loads(request.content)
    payload = json.loads(body['messages'][1]['content'].split('\\n', 1)[1])
    text = payload['messages'][-1]['text']
    action = text.split('нужно', 1)[-1].strip(' .,!?:;') if 'нужно' in text else None
    proposal = {
        'schema_version': 1, 'decision': 'CREATE_TASK' if action else 'DEFER_DECISION',
        'executor': 'OWNER', 'action': action if action and action in text else None,
        'temporal_expression': None, 'source_refs': ['m1'], 'task_ref': None,
        'requires_confirmation': True, 'reason_code': 'METRICS_MOCK',
    }
    return httpx.Response(200, json={'choices': [{'message': {'content': json.dumps(proposal, ensure_ascii=False)}}]})
provider = ProviderAdvisor('local', transport=httpx.MockTransport(handler), timeout=2.0)
mock_cases = [
    'Завтра в 18:00 нужно отправить презентацию',
    'В пятницу надо подписать акт',
    'Через час необходимо проверить сервер',
    'До вечера нужно оплатить счёт',
    'Завтра утром надо позвонить в сервис',
] * 4
mock_latencies = []
mock_calls_before = provider.stats.get('calls', 0)
t0 = time.perf_counter()
for text in mock_cases:
    s = time.perf_counter()
    decide(text, 'peer', base, 'Europe/Moscow', advisor=provider)
    mock_latencies.append((time.perf_counter() - s) * 1000.0)
mock_wall = time.perf_counter() - t0
mock_calls = provider.stats.get('calls', 0) - mock_calls_before
ml = sorted(mock_latencies)
result = {
    'rows': len(rows),
    'engine_seconds': round(total, 4),
    'engine_ms_p50': pct(0.5), 'engine_ms_p95': pct(0.95), 'engine_ms_p99': pct(0.99),
    'engine_ms_max': round(max(lat), 4) if lat else 0.0,
    'engine_peak_rss_kb': rss_engine,
    'decisions': decisions,
    'llm_mock_cases': len(mock_cases), 'llm_mock_calls': mock_calls,
    'llm_mock_seconds': round(mock_wall, 4),
    'llm_mock_ms_mean': round(sum(ml)/max(1, len(ml)), 4),
    'llm_mock_ms_p95': round(ml[min(len(ml)-1, int(round((len(ml)-1)*0.95)))], 4) if ml else 0.0,
    'llm_mock_peak_rss_kb': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    'provider_mode': 'mock/local ProviderAdvisor HTTP transport; no external network',
}
output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\\n', encoding='utf-8')
print(json.dumps(result, ensure_ascii=False))
"""


RECEIPT = """
import json, sys, types
from pathlib import Path
from unittest.mock import patch
stage, app, backup, commit, previous, directory, key_path = sys.argv[1:8]
sys.path.insert(0, stage)
from ops import deployment_receipt_2511 as receipt
from deployment_events import verify_envelope
fake_model = types.ModuleType("search_model")
fake_model.default_encoder = lambda: types.SimpleNamespace(encode=lambda *args, **kwargs: None)
expected_runtime = receipt.release_runtime("2.5.8 RC")
props = {
    "ActiveState": "active",
    "User": "journal",
    "WorkingDirectory": app,
    "ExecStart": "{ path=" + expected_runtime + " ; argv[]=" + expected_runtime + " " + app + "/bot_22_experimental.py ; ignore_errors=no }",
    "Description": "Telegram Journal 2.5.8 RC",
    "MainPID": "424242",
}
def fake_systemd(unit, prop):
    return props[prop]
with patch.dict(sys.modules, {"search_model": fake_model}), patch.object(receipt, "check", return_value=0), patch.object(receipt, "systemd", side_effect=fake_systemd), patch.object(receipt, "process_arguments", return_value=[expected_runtime.encode(), (app + "/bot_22_experimental.py").encode(), b""]):
    ident = receipt.create_receipt(Path(app), Path(backup), commit, previous, environment="test", enabled=False,
                                   directory=Path(directory), key_path=Path(key_path))
out = Path(directory)
identity = json.loads((out / "installed.json").read_bytes())
events = sorted(out.glob("event-*.json"))
if len(events) != 1:
    raise RuntimeError("receipt event count mismatch")
envelope = json.loads(events[0].read_bytes())
public = (out / "deployment.pub").read_bytes()
verified = verify_envelope(envelope, public, identity, "2.5.8 RC", environment="test")
if verified.data["deployment_id"] != ident or identity["release_version"] != "2.5.8 RC" or identity["release_commit"] != commit:
    raise RuntimeError("receipt identity binding mismatch")
if verified.data["announcement_enabled"] is not False or not all(verified.data[k] is True for k in ("manifest_verified", "health_verified", "backup_verified")):
    raise RuntimeError("receipt flags mismatch")
if verified.data["previous_version"] != previous:
    raise RuntimeError("receipt previous version mismatch")
print(json.dumps({"result": "PASS", "release_version": identity["release_version"], "environment": identity["environment"], "commit": identity["release_commit"]}))
"""


def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def protected(path):
    for parent in (*reversed(path.parents), path):
        info = parent.lstat()
        require(info.st_uid == 0 and not info.st_mode & 0o022 and not stat.S_ISLNK(info.st_mode),
                'Незащищённый путь стенда')


def guard(work, *, mode='lifecycle'):
    require(sys.platform == 'linux' and os.geteuid() == 0, 'Требуется Linux systemd sandbox')
    require(work.is_absolute() and work.parent == QA_ROOT and work.resolve() == work,
            'Требуется новый каталог в /var/lib/telegram-journal-qa')
    protected(work)
    require(work.stat().st_mode & 0o077 == 0, 'Каталог стенда должен иметь права 0700')
    cgroup = Path('/proc/self/cgroup').read_text()
    require(re.search(r'/telegram-journal-qa-' + re.escape(mode) + r'-[0-9a-f]+\.service$', cgroup, re.M) is not None,
            'Требуется отдельный transient unit telegram-journal-qa-*')
    status = Path('/proc/self/status').read_text()
    require(re.search(r'^CapEff:\s+0+$', status, re.M) is not None
            and re.search(r'^NoNewPrivs:\s+1$', status, re.M) is not None, 'Требуется сброс привилегий unit')
    for path in ('/opt/telegram-journal/app', '/etc/telegram-journal', '/var/backups/telegram-journal',
                 '/var/backups/telegram-journal-code', '/var/lib/telegram-journal-deployments',
                 '/run/systemd/private', '/run/dbus/system_bus_socket'):
        require(not os.access(path, os.R_OK), 'Рабочий путь виден внутри стенда')
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM):
            raise RuntimeError('Сеть доступна внутри стенда')
    except OSError:
        pass
    return cgroup.strip()


def unpack(archive, commit, destination):
    protected(archive)
    with zipfile.ZipFile(archive) as source:
        require(source.comment == commit.encode('ascii'), 'Архив относится к другому SHA')
        names = set()
        size = 0
        for entry in source.infolist():
            name = entry.filename.rstrip('/')
            path = PurePosixPath(name)
            size += entry.file_size
            require(name == path.as_posix() and not path.is_absolute() and '..' not in path.parts
                    and not any(char in name for char in '\\:\r\n\0') and name not in names
                    and not stat.S_ISLNK(entry.external_attr >> 16) and size <= 256 * 1024**2,
                    'Недопустимое содержимое архива')
            names.add(name)
        require(len(names) <= 5000, 'Слишком большой архив')
        destination.mkdir()
        source.extractall(destination)


def directory_size(path):
    total = 0
    if path.exists():
        for item in path.rglob('*'):
            try:
                if item.is_file() and not item.is_symlink():
                    total += item.stat().st_size
            except OSError:
                pass
    return total


def proc_usage(pid, clk):
    try:
        fields = Path(f'/proc/{pid}/stat').read_text().split()
        cpu = (int(fields[13]) + int(fields[14])) / clk
        vm = None
        for line in Path(f'/proc/{pid}/status').read_text().splitlines():
            if line.startswith('VmRSS:'):
                vm = int(line.split()[1])
                break
        return cpu, vm
    except (OSError, ValueError, IndexError):
        return None, None


def run(work, candidate, commit, archive_hash, old_version=OLD_VERSION,
        baseline_sha=BASELINE, report_name='linux-rehearsal-258.json'):
    cgroup = guard(work)
    baseline = baseline_sha
    new_version = NEW_VERSION
    report = dict(format=2, result='FAIL', source_commit=commit, baseline=baseline,
                  previous_version=old_version,
                  archive_sha256=archive_hash, scope='ISOLATED_LINUX_INSTALL_ROLLBACK_258',
                  synthetic_only=True, cgroup=cgroup, checks={})
    stage = work / 'candidate'
    app = work / 'app'
    home = work / 'home'
    backups = work / 'backups'
    previous = work / 'rollback' / 'code'
    restore = work / 'restore'
    identity = work / 'synthetic.agekey'
    home.mkdir(mode=0o700)
    restore.mkdir(mode=0o700)
    env = dict(PATH='/usr/sbin:/usr/bin:/sbin:/bin', HOME=str(home), TMPDIR=str(work),
               LANG='C.UTF-8', PYTHONUTF8='1', PYTHONDONTWRITEBYTECODE='1', VOICE_ENABLED='0',
               OPENBLAS_NUM_THREADS='1', JOURNAL_SEARCH_MODEL_DIR=str(work / 'models'))

    def step(name, command, *, cwd=app, expected_error=None, timeout=120):
        result = subprocess.run([str(value) for value in command], cwd=cwd, env=env,
                                capture_output=True, text=True, encoding='utf-8', timeout=timeout)
        (work / (name + '.log')).write_text(result.stdout + result.stderr, encoding='utf-8')
        if expected_error is None:
            require(result.returncode == 0, name + ' завершился ошибкой')
        else:
            require(result.returncode != 0 and expected_error in result.stderr, name + ' не отказал ожидаемым образом')
        report['checks'][name] = 'PASS'
        return result.stdout.strip()

    def ready(name, version, *, crash=False):
        from ops.recovery_gate_2503 import qualifies
        health = app / '.journal-health.json'
        health.unlink(missing_ok=True)
        rss_peak = 0
        cpu_peak = 0.0
        stable = None
        started = time.monotonic()
        clk = os.sysconf('SC_CLK_TCK')
        with (work / (name + '.log')).open('wb') as log:
            child = subprocess.Popen([sys.executable, '-I', '-u', '-c', START], cwd=app, env=env,
                                     stdout=log, stderr=subprocess.STDOUT)
            try:
                while time.monotonic() - started < 90:
                    require(child.poll() is None, name + ' завершился до readiness')
                    cpu, rss = proc_usage(child.pid, clk)
                    if cpu is not None:
                        cpu_peak = max(cpu_peak, cpu)
                    if rss is not None:
                        rss_peak = max(rss_peak, rss)
                    try:
                        status = json.loads(health.read_bytes())
                    except FileNotFoundError:
                        time.sleep(.5)
                        continue
                    good = (status.get('version') == version and status.get('state') == 'HEALTHY'
                            and status.get('readiness') == 'READY' and not status.get('reasons')
                            and qualifies(status, time.time()) and status.get('inbox') == 0)
                    now = time.monotonic()
                    stable = (stable if stable is not None else now) if good else None
                    if stable is not None and now - stable >= 15:
                        if crash:
                            child.kill()
                            child.wait(timeout=15)
                            report['checks'][name + '_killed_for_recovery'] = 'PASS'
                            report.setdefault('crash', {})['killed_after_healthy_seconds'] = round(now - started, 2)
                            return
                        break
                    time.sleep(.5)
                else:
                    require(False, name + ' не подтвердил HEALTHY/READY')
            finally:
                if child.poll() is None:
                    child.terminate()
                    try:
                        child.wait(timeout=45)
                    except subprocess.TimeoutExpired:
                        child.kill()
                        child.wait()
                        raise
            if not crash:
                require(child.returncode == 0, name + ' аварийно остановился')
        report['checks'][name] = 'PASS'
        report.setdefault('resources', {})[name] = {
            'peak_rss_kb': rss_peak or None,
            'cpu_seconds': round(cpu_peak, 3),
            'ready_wall_seconds': round(time.monotonic() - started, 2),
        }

    try:
        require(digest(candidate) == archive_hash, 'SHA-256 исходного архива кандидата не совпал')
        unpack(candidate, commit, stage)
        unpack(work / 'baseline.zip', baseline, app)
        sys.path.insert(0, str(stage))
        from ops.verify_local_release import protected_tree
        protected_tree(stage)
        report['checks']['protected_stage'] = 'PASS'
        controller = stage / 'ops/release_files.py'
        baseline_manifest = work / 'baseline.sha256'
        protected(baseline_manifest)
        python = sys.executable
        step('baseline_bytes', ['sha256sum', '--strict', '--quiet', '-c', baseline_manifest])
        step('candidate_manifest', [python, '-I', controller, 'validate', '--source', stage])
        step('dependencies', [python, '-I', '-m', 'pip', 'check'])
        step('deployment_smoke', [python, '-I', stage / 'ops/deployment_smoke.py',
                                  '--output', work / 'deployment-smoke-258.json'], cwd=stage, timeout=180)
        stage.chmod(0o775)
        try:
            step('writable_stage_refused', ['bash', stage / 'ops/install_candidate.sh'],
                 expected_error='Release and every parent must be root-owned')
        finally:
            stage.chmod(0o700)
        step('baseline_fixture', [python, '-I', '-c', FIXTURE, 'seed', old_version])
        (app / '.bot-token').write_text('99:SYNTHETIC-NOT-A-TELEGRAM-TOKEN\n', encoding='ascii')
        key_dir = home / '.telegram-journal-keys'
        key = key_dir / '99.key'
        original_key = digest(key)
        ready('baseline_runtime', old_version)
        step('synthetic_recipient', ['age-keygen', '-o', identity])
        recipient = step('recipient_public_key', ['age-keygen', '-y', identity])
        step('backup', [python, '-I', '-c', BACKUP, stage, '--app', app,
                        '--key-dir', key_dir, '--output-dir', backups, '--recipient', recipient])
        snapshot, = backups.glob('application-*.tar.gz.age')
        step('backup_verification', [python, '-I', stage / 'ops/deployment_receipt_2511.py',
                                      '--verify-backup', snapshot])
        with (restore / 'snapshot.tar.gz').open('xb') as stream:
            subprocess.run(['age', '--decrypt', '-i', identity, snapshot], env=env, stdout=stream,
                           check=True, timeout=90)
        with tarfile.open(restore / 'snapshot.tar.gz', mode='r:gz') as archive:
            for name in ('app/journal-99.sqlite3', 'keys/99.key'):
                with archive.extractfile(name) as source, (restore / Path(name).name).open('xb') as target:
                    shutil.copyfileobj(source, target)
        from ops.backup_application import verify_key
        require(digest(restore / '99.key') == original_key
                and verify_key(restore / 'journal-99.sqlite3', restore / '99.key') > 0,
                'Ключ или содержимое копии повреждены')
        with closing(sqlite3.connect(restore / 'journal-99.sqlite3')) as restored:
            require(restored.execute('PRAGMA integrity_check').fetchone() == ('ok',), 'SQLite копии повреждён')
        restore_script = FIXTURE.replace('str(Path.cwd())', repr(str(app)))
        step('restored_profile', [python, '-I', '-c', restore_script, 'probe', old_version, restore / '99.key'], cwd=restore)
        report['checks']['backup_restore'] = 'PASS'
        step('install', [python, '-I', controller, 'install', '--source', stage, '--app', app, '--previous', previous])
        step('installed_bytes', [python, '-I', controller, 'validate', '--source', app])
        step('migration', [python, '-I', stage / 'ops/migrate_258.py', '--app', app])
        step('migration_idempotent', [python, '-I', stage / 'ops/migrate_258.py', '--app', app])
        step('candidate_fixture', [python, '-I', '-c', FIXTURE, 'probe', new_version])
        ready('candidate_runtime', new_version)
        ready('candidate_restart', new_version)
        ready('candidate_crash', new_version, crash=True)
        ready('candidate_after_crash', new_version)
        step('candidate_fixture_after_crash', [python, '-I', '-c', FIXTURE, 'probe', new_version])
        report['checks']['crash_recovery'] = 'PASS'
        # Load/latency/LLM-impact metrics in-process (mock only, no external LLM).
        metrics_file = work / 'lifecycle-metrics-258.json'
        step('metrics', [python, '-I', '-c', METRICS, str(stage), str(metrics_file)], timeout=180)
        report['metrics'] = json.loads(metrics_file.read_text(encoding='utf-8'))
        # Rollback guard and actual manual rollback.
        rollback_guard = [python, '-I', stage / 'ops/prepare_rollback_2511.py', '--app', app,
                          '--previous-version', old_version]
        with closing(sqlite3.connect(app / 'journal-99.sqlite3')) as db, db:
            db.execute('CREATE TABLE IF NOT EXISTS jr_sends(id INTEGER PRIMARY KEY,state TEXT NOT NULL,run TEXT NOT NULL,updated REAL NOT NULL)')
            db.execute("INSERT INTO jr_sends VALUES (-1,'UNKNOWN','qa-rehearsal',?)", (time.time(),))
        step('ambiguous_delivery_refused', rollback_guard, expected_error='ROLLBACK_BLOCKED_UNKNOWN_DELIVERY')
        with closing(sqlite3.connect(app / 'journal-99.sqlite3')) as db, db:
            db.execute("DELETE FROM jr_sends WHERE id=-1 AND run='qa-rehearsal'")
        step('rollback_guard', rollback_guard)
        step('rollback', [python, '-I', controller, 'rollback', '--app', app, '--previous', previous])
        step('rollback_validate', [python, '-I', controller, 'validate', '--source', app])
        step('rollback_bytes', ['sha256sum', '--strict', '--quiet', '-c', baseline_manifest])
        step('rollback_fixture', [python, '-I', '-c', FIXTURE, 'probe', old_version])
        ready('rollback_runtime', old_version)
        step('reinstall', [python, '-I', controller, 'install', '--source', stage, '--app', app,
                           '--previous', work / 'reinstall-rollback' / 'code'])
        step('reinstall_validate', [python, '-I', controller, 'validate', '--source', app])
        step('reinstall_migration', [python, '-I', stage / 'ops/migrate_258.py', '--app', app])
        step('reinstall_fixture', [python, '-I', '-c', FIXTURE, 'probe', new_version])
        ready('reinstall_runtime', new_version)
        # Synthetic isolated receipt: environment=test, temp directory/key; no production path.
        receipt_dir = work / 'synthetic-receipts'
        receipt_key = work / 'synthetic-receipt-key' / 'deployment.key'
        smoke_output = work / 'deployment-smoke-258.json'
        require(smoke_output.is_file() and json.loads(smoke_output.read_text(encoding='utf-8')).get('result') == 'PASS',
                'deployment smoke report not PASS')
        step('deployment_receipt', [python, '-I', '-c', RECEIPT, str(stage), str(app), str(snapshot), commit,
                                    old_version, str(receipt_dir), str(receipt_key)])
        shutil.rmtree(receipt_dir, ignore_errors=True)
        shutil.rmtree(receipt_key.parent, ignore_errors=True)
        require(digest(key) == original_key, 'Ключ профиля изменился')
        report['checks']['original_key'] = 'PASS'
        report['storage'] = {
            'stage_bytes': directory_size(stage),
            'app_bytes': directory_size(app),
            'backup_age_bytes': snapshot.stat().st_size,
            'restore_bytes': directory_size(restore),
            'rollback_bytes': directory_size(work / 'rollback'),
            'database_bytes': (app / 'journal-99.sqlite3').stat().st_size,
            'total_work_bytes': directory_size(work),
        }
        report['result'] = 'PASS'
    except Exception as error:
        report['error'] = str(error)
        raise
    finally:
        report['limitations'] = [
            'Изолированный transient systemd unit с отключённой сетью/root-capabilities; production-пути /opt, /etc, /var/lib/telegram-journal* недоступны и не изменяются.',
            'Реальный Telegram заменён синтетическим HOOK; внешний LLM/ASR не используется, LLM-влияние измерено через mock ProviderAdvisor.',
            'Production systemd drop-in и реальный VPS-деплой выполняются только владельцем; Linux lifecycle подтверждает install/backup/migrate/rollback/reinstall скрипты и runtime Health/Recovery в изоляции.',
        ]
        (work / report_name).write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work', type=Path, required=True)
    parser.add_argument('--commit', required=True)
    parser.add_argument('--archive-sha256', required=True)
    parser.add_argument('--rehearsal-258', action='store_true')
    parser.add_argument('--old-version', default=OLD_VERSION)
    parser.add_argument('--baseline-sha', default=BASELINE)
    parser.add_argument('--report-name', default='linux-rehearsal-258.json')
    args = parser.parse_args()
    require(re.fullmatch('[a-f0-9]{40}', args.commit) and re.fullmatch('[a-f0-9]{64}', args.archive_sha256),
            'Требуется точный SHA коммита и SHA-256 архива')
    require(re.fullmatch('[a-f0-9]{40}', args.baseline_sha), 'Требуется точный SHA baseline')
    require(args.old_version in ('2.5.7.1 RC', '2.5.7 RC'), 'Недопустимый previous baseline')
    require(re.fullmatch(r'[A-Za-z0-9_.-]+\.json', args.report_name), 'Недопустимое имя отчёта')
    os.umask(0o077)
    run(args.work, args.work / 'source.zip', args.commit, args.archive_sha256,
        old_version=args.old_version, baseline_sha=args.baseline_sha,
        report_name=args.report_name)
