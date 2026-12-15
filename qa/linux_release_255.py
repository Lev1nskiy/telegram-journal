"""Репетиция backup, замены кода, миграции и отката в отдельном systemd unit."""

import argparse
import hashlib
import json
import os
import re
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
BASELINE = 'd657f9832db406037db7f5b0130f4a9e967584d2'
BASELINE_252 = 'caf1f9ab6859fe0d9cbf0b2523a84d47a669118f'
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
    require(re.search(r'/telegram-journal-qa-'+re.escape(mode)+r'-[0-9a-f]+\.service$', cgroup, re.M) is not None,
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


def run(work, candidate, commit, archive_hash, *, rehearsal_2521=False, rehearsal_255=False, rehearsal_2551=False):
    cgroup = guard(work)
    baseline = BASELINE_252 if rehearsal_2521 else BASELINE
    old_version = '2.5.2 RC' if rehearsal_2521 else '2.5.1.1 RC'
    new_version = '2.5.3 RC' if rehearsal_2521 else '2.5.2 RC'
    if rehearsal_255:
        rehearsal_2521 = True  # Отдельный эталон манифеста и локальная модель.
        baseline = '597e32397071356cf407a097a7d24a36da617b64'
        old_version, new_version = '2.5.4 RC', '2.5.5 RC'
    if rehearsal_2551:
        rehearsal_2521 = True
        baseline = '3266e29099a6873053cc36ed3e444fcc79c2ecc9'
        old_version, new_version = '2.5.5 RC', '2.5.5.1 RC'
    report = dict(format=2, result='FAIL', source_commit=commit, baseline=baseline, archive_sha256=archive_hash,
                  scope='ISOLATED_LINUX_INSTALL_ROLLBACK', synthetic_only=True, cgroup=cgroup, checks={})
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
               LANG='C.UTF-8', PYTHONUTF8='1', VOICE_ENABLED='0', OPENBLAS_NUM_THREADS='1',
               JOURNAL_SEARCH_MODEL_DIR=str(work / 'models') if rehearsal_2521 else '/opt/journal-search-models')

    def step(name, command, *, cwd=app, expected_error=None):
        result = subprocess.run([str(value) for value in command], cwd=cwd, env=env,
                                capture_output=True, text=True, encoding='utf-8', timeout=90)
        (work / (name + '.log')).write_text(result.stdout + result.stderr, encoding='utf-8')
        if expected_error is None:
            require(result.returncode == 0, name + ' завершился ошибкой')
        else:
            require(result.returncode != 0 and expected_error in result.stderr, name + ' не отказал ожидаемым образом')
        report['checks'][name] = 'PASS'
        return result.stdout.strip()

    def ready(name, version):
        from ops.recovery_gate_2503 import qualifies
        health = app / '.journal-health.json'
        health.unlink(missing_ok=True)
        with (work / (name + '.log')).open('wb') as log:
            started = time.monotonic()
            child = subprocess.Popen([sys.executable, '-I', '-u', '-c', START], cwd=app, env=env,
                                     stdout=log, stderr=subprocess.STDOUT)
            try:
                stable = None
                while time.monotonic()-started < 90:
                    require(child.poll() is None, name + ' завершился до readiness')
                    try:
                        status = json.loads(health.read_bytes())
                    except FileNotFoundError:
                        time.sleep(.5)
                        continue
                    good = (status.get('version') == version and status.get('state') == 'HEALTHY'
                            and status.get('readiness') == 'READY' and not status.get('reasons')
                            and qualifies(status,time.time()) and status.get('inbox') == 0)
                    now = time.monotonic()
                    stable = (stable if stable is not None else now) if good else None
                    if stable is not None and now-stable >= 15:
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
            require(child.returncode == 0, name + ' аварийно остановился')
        report['checks'][name] = 'PASS'

    try:
        require(digest(candidate) == archive_hash, 'SHA-256 исходного архива кандидата не совпал')
        unpack(candidate, commit, stage)
        unpack(work / 'baseline.zip', baseline, app)
        sys.path.insert(0, str(stage))
        from ops.verify_local_release import protected_tree
        protected_tree(stage)
        report['checks']['protected_stage'] = 'PASS'
        controller = stage / 'ops/release_files.py'
        baseline_manifest = work / 'baseline.sha256' if rehearsal_2521 else stage / 'ops/baseline_2_5_1_1.sha256'
        if rehearsal_2521:
            protected(baseline_manifest)
        python = sys.executable
        step('baseline_bytes', ['sha256sum', '--strict', '--quiet', '-c', baseline_manifest])
        step('candidate_manifest', [python, '-I', controller, 'validate', '--source', stage])
        step('dependencies', [python, '-I', '-m', 'pip', 'check'])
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
        step('migration', [python, '-I', stage / 'ops/migrate_251.py', '--app', app])
        step('candidate_fixture', [python, '-I', '-c', FIXTURE, 'probe', new_version])
        ready('candidate_runtime', new_version)
        ready('candidate_restart', new_version)
        rollback_guard = [python, '-I', stage / 'ops/prepare_rollback_2511.py', '--app', app,
                          '--previous-version', old_version]
        with closing(sqlite3.connect(app / 'journal-99.sqlite3')) as db, db:
            db.execute('CREATE TABLE IF NOT EXISTS jr_sends(id INTEGER PRIMARY KEY,state TEXT NOT NULL,run TEXT NOT NULL,updated REAL NOT NULL)')
            db.execute("INSERT INTO jr_sends VALUES (-1,'UNKNOWN','qa-rehearsal',?)", (time.time(),))
        step('ambiguous_delivery_refused', rollback_guard, expected_error='ROLLBACK_BLOCKED_UNKNOWN_DELIVERY')
        with closing(sqlite3.connect(app / 'journal-99.sqlite3')) as db, db:
            db.execute("DELETE FROM jr_sends WHERE id=-1 AND run='qa-rehearsal'")
        step('rollback_guard', rollback_guard)
        # Исполняем тот же обработчик ERR с реальным возвратом кода в изолированном профиле.
        installer = stage / ('ops/install_2551.sh' if rehearsal_2551 else 'ops/install_255.sh')
        trap_line=next(line for line in installer.read_text(encoding='utf8').splitlines()
                       if line.startswith("trap 'restore;"))
        require(trap_line=="trap 'restore; exit 1' ERR INT TERM","Изменена защита автоматического возврата")
        fault='''set -Eeuo pipefail
args=("$@")
restore() {
    trap - ERR INT TERM
    set -- "${args[@]}"
    "$1" -I "$2" --app "$3" --previous-version "$4"
    "$1" -I "$5" rollback --app "$3" --previous "$6"
    echo QA_AUTOMATIC_ROLLBACK_COMPLETED >&2
}
'''+trap_line+'\nfalse\n'
        step('rollback', ['/bin/bash','-c',fault,'qa',python,stage/'ops/prepare_rollback_2511.py',app,old_version,
                          controller,previous],expected_error='QA_AUTOMATIC_ROLLBACK_COMPLETED')
        report['checks']['automatic_rollback_on_error']='PASS'
        step('rollback_bytes', ['sha256sum', '--strict', '--quiet', '-c', baseline_manifest])
        step('rollback_fixture', [python, '-I', '-c', FIXTURE, 'probe', old_version])
        ready('rollback_runtime', old_version)
        step('reinstall', [python, '-I', controller, 'install', '--source', stage, '--app', app,
                           '--previous', work / 'reinstall-rollback' / 'code'])
        step('reinstall_migration', [python, '-I', stage / 'ops/migrate_251.py', '--app', app])
        ready('reinstall_runtime', new_version)
        require(digest(key) == original_key, 'Ключ профиля изменился')
        report['checks']['original_key'] = 'PASS'
        report['result'] = 'PASS'
    except Exception as error:
        report['error'] = str(error)
        raise
    finally:
        report['limitations'] = ['Отдельный systemd unit, реальные механизмы установки, синтетический Telegram.',
                                 'Production verifier и ресурсный профиль оцениваются отдельно.']
        (work / 'linux-rehearsal-252.json').write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work', type=Path, required=True)
    parser.add_argument('--commit', required=True)
    parser.add_argument('--archive-sha256', required=True)
    parser.add_argument('--rehearsal-2521', action='store_true')
    parser.add_argument('--rehearsal-255', action='store_true')
    parser.add_argument('--rehearsal-2551', action='store_true')
    args = parser.parse_args()
    require(re.fullmatch('[a-f0-9]{40}',args.commit) and re.fullmatch('[a-f0-9]{64}',args.archive_sha256),
            'Требуется точный SHA коммита и SHA-256 архива')
    os.umask(0o077)
    run(args.work, args.work / 'source.zip', args.commit, args.archive_sha256,
        rehearsal_2521=args.rehearsal_2521, rehearsal_255=args.rehearsal_255,
        rehearsal_2551=args.rehearsal_2551)
