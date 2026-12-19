#!/bin/bash
# Telegram Journal 2.5.8.1 RC — controlled automated install/rollback.
# Supports 2.5.8 RC and earlier approved manifests.  Detects the actual
# installed manifest/runtime, creates and verifies an encrypted backup before
# stopping the service, validates candidate bytes and idempotent migration,
# checks Health/Recovery/SQLite/Vault/queues/smoke/stability, and automatically
# restores the exact previous code on a critical failure.  Never sends
# announcements, never creates DEPLOYMENT_VERIFIED and never overwrites the
# existing installed.json baseline.
set -Eeuo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
unset PYTHONPATH PYTHONHOME BASH_ENV ENV CDPATH
umask 077

stage=/opt/telegram-journal-releases/2.5.8.1
app=/opt/telegram-journal/app
runtime=/opt/journal-runtime-2.5.8.1
old_runtime=''
py=$runtime/bin/python
unit=telegram-journal.service
root=/var/backups/telegram-journal-code
receipt=/var/lib/telegram-journal-deployments/installed.json
controller=$stage/ops/release_files.py
drop=/etc/systemd/system/telegram-journal.service.d/zzz-zz-2.5.8_1.conf
baseline_manifest=ops/baseline_2_5_6_2.sha256
baseline_version=''
baseline_sha=''
original=''
previous_version_file=''

[[ $EUID == 0 && $(realpath "$0") == "$stage/ops/install_2581.sh" ]]

trusted() {
    local p=$1
    while true; do
        [[ ! -L $p && $(stat -c %u "$p") == 0 && $((8#$(stat -c %a "$p") & 022)) == 0 ]] || return 1
        [[ $p != / ]] || break
        p=$(dirname "$p")
    done
}
tree() {
    trusted "$1"
    [[ -z $(find "$1" \( ! -user root -o -type l -o -perm /022 \) -print -quit) ]]
}
tree "$stage"
trusted "$root"
trusted "$(dirname "$receipt")"
[[ -f $receipt && ! -L $receipt ]]
trusted "$(realpath /usr/bin/python3)"
exec 9>"$root/update.lock"
flock -n 9

validate() {
    [[ $(sha256sum "$1/SHA256SUMS" | cut -d' ' -f1) == "$2" ]] || return 1
    /usr/bin/python3 -IB "$controller" validate --source "$1"
}
health() {
    systemctl start "$unit"
    systemctl is-active --quiet "$unit"
    /usr/bin/python3 -IB "$stage/ops/recovery_gate_2503.py" --app "$app" --unit "$unit" --output "$work/$1.json"
    /usr/bin/python3 -I -c 'import json,sys;sys.exit(json.load(open(sys.argv[1])).get("fully_recovered") is not True)' "$work/$1.json"
}
stability() {
    local pid restarts i
    pid=$(systemctl show "$unit" -p MainPID --value)
    [[ $pid != 0 ]]
    for i in $(seq 1 10); do
        restarts=$(systemctl show "$unit" -p NRestarts --value)
        [[ $(systemctl show "$unit" -p MainPID --value) == "$pid" && $restarts == 0 ]] || return 1
        systemctl is-active --quiet "$unit" || return 1
        sleep 1
    done
}
sqlite_and_vault() {
    runuser -u journal -- "$py" -IB - "$app" <<'PY'
import sqlite3, stat, sys
from pathlib import Path
app = Path(sys.argv[1])
paths = list(app.glob('journal-*.sqlite3')) + list(app.glob('accounts-*/journal-*.sqlite3'))
if not paths:
    raise SystemExit('SQLITE_PROFILE_MISSING')
for path in paths:
    if path.is_symlink():
        raise SystemExit('UNSAFE_DATABASE_PATH')
    with sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True) as db:
        if db.execute('PRAGMA quick_check').fetchone() != ('ok',):
            raise SystemExit('SQLITE_INTEGRITY_FAILED')
vault = Path('/var/lib/telegram-journal-stories/profiles.sqlite')
if vault.exists():
    info = vault.lstat()
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        raise SystemExit('UNSAFE_VAULT_PATH')
    with sqlite3.connect(vault.resolve().as_uri() + '?mode=ro', uri=True) as db:
        if db.execute('PRAGMA quick_check').fetchone() != ('ok',):
            raise SystemExit('VAULT_INTEGRITY_FAILED')
PY
}
queues_ok() {
    /usr/bin/python3 -I - "$app/.journal-health.json" <<'PY'
import json, sys
h = json.load(open(sys.argv[1], encoding='utf-8'))
if not h.get('healthy') or h.get('readiness') != 'READY' or h.get('reasons'):
    raise SystemExit('HEALTH_NOT_READY')
if h.get('outbox', {}).get('unknown', 0) or h.get('outbox', {}).get('count', 0) < 0:
    raise SystemExit('OUTBOX_UNKNOWN_OR_INVALID')
PY
}
restore() {
    trap - ERR INT TERM
    set +e
    systemctl stop "$unit"
    [[ $(systemctl show "$unit" -p MainPID --value) == 0 ]] || { echo RC2581_ROLLBACK_FAILED_PID >&2; exit 1; }
    runuser -u journal -- "$old_runtime/bin/python" -IB "$stage/ops/prepare_rollback_2511.py" --app "$app" --previous-version "$baseline_version"
    if [[ -f $work/code/rollback.json ]]; then
        /usr/bin/python3 -IB "$controller" rollback --app "$app" --previous "$work/code"
    fi
    validate "$app" "$original" || { echo RC2581_ROLLBACK_VALIDATE_FAILED >&2; exit 1; }
    if [[ -f $drop ]]; then
        cmp "$work/release2581.conf" "$drop" && unlink "$drop"
        systemctl daemon-reload
    fi
    # installed.json is intentionally never overwritten; restore the saved
    # copy only if an operator or interrupted tool changed it.
    if ! cmp -s "$work/installed.json" "$receipt"; then
        install -m 644 "$work/installed.json" "$receipt.rc2581-tmp"
        mv -T "$receipt.rc2581-tmp" "$receipt"
    fi
    health restored >/dev/null 2>&1
    echo "RC2581_ROLLED_BACK work=$work previous=$baseline_version backup=${backup:-unknown}"
    exit 1
}

if [[ ${1:-} == rollback ]]; then
    work=${2:?Supply exact rollback directory}
    [[ $work =~ ^/var/backups/telegram-journal-code/rc2581-[A-Za-z0-9]{8}$ ]]
    tree "$work"
    [[ -f $work/code/rollback.json && -f $work/commit && -f $work/manifest && -f $work/installed.json && -f $work/previous_manifest && -f $work/previous_version && -f $work/old_runtime ]]
    backup=$(cat "$work/backup" 2>/dev/null || true)
    [[ $backup == /var/backups/telegram-journal/application-*.tar.gz.age ]]
    original=$(cat "$work/previous_manifest")
    baseline_version=$(cat "$work/previous_version")
    old_runtime=$(cat "$work/old_runtime")
    [[ -x $old_runtime/bin/python ]]
    trap 'echo RC2581_ROLLBACK_FAILED >&2; exit 1' ERR INT TERM
    validate "$app" "$(cat "$work/manifest")"
    /usr/bin/python3 -IB "$stage/ops/deployment_receipt_2511.py" --verify-backup "$backup"
    systemctl stop "$unit"
    [[ $(systemctl show "$unit" -p MainPID --value) == 0 ]]
    trap 'systemctl start "$unit"; echo RC2581_ROLLBACK_BLOCKED >&2; exit 1' ERR INT TERM
    runuser -u journal -- "$old_runtime/bin/python" -IB "$stage/ops/prepare_rollback_2511.py" --app "$app" --previous-version "$baseline_version"
    trap 'echo RC2581_ROLLBACK_FAILED >&2; exit 1' ERR INT TERM
    /usr/bin/python3 -IB "$controller" rollback --app "$app" --previous "$work/code"
    validate "$app" "$original"
    if [[ -f $drop ]]; then cmp "$work/release2581.conf" "$drop" && unlink "$drop"; systemctl daemon-reload; fi
    if ! cmp -s "$work/installed.json" "$receipt"; then
        install -m 644 "$work/installed.json" "$receipt.rc2581-tmp"
        mv -T "$receipt.rc2581-tmp" "$receipt"
    fi
    health restored
    trap - ERR INT TERM
    echo RC2581_ROLLED_BACK
    exit 0
fi

[[ ${1:-} == install ]]
[[ ${JOURNAL_RELEASE_COMMIT:-} =~ ^[0-9a-f]{40}$ ]]
[[ ! -e $drop && ! -L $drop ]]
[[ $(systemctl show "$unit" -p NRestarts --value) == 0 ]]
[[ $(systemctl show "$unit" -p MainPID --value) != 0 ]]
recipient=${2:-}
if [[ -z $recipient && -f /etc/journal-backup.recipient && ! -L /etc/journal-backup.recipient ]]; then
    recipient=$(cat /etc/journal-backup.recipient)
fi
[[ $recipient =~ ^age1[a-z0-9]{58}$ ]]
age --version >/dev/null
id journal >/dev/null
avail_kb=$(df -Pk /var | awk 'NR==2{print $4}')
mem_kb=$(awk '/MemAvailable:/{print $2}' /proc/meminfo)
(( avail_kb >= 1048576 && mem_kb >= 262144 )) || { echo 'Недостаточно диска или памяти для безопасной установки.' >&2; exit 1; }
systemctl is-active --quiet "$unit"
trusted /etc/telegram-journal
config=/etc/telegram-journal/story.json
trusted "$config"
[[ $(stat -c %a "$config") == 600 ]]
/usr/bin/python3 -I - "$config" <<'PY'
import sys, json, re, base64
cfg = json.load(open(sys.argv[1]))
if not (type(cfg['api_id']) is int and cfg['api_id'] > 0 and re.fullmatch('[a-f0-9]{32}', cfg['api_hash']) and len(base64.b64decode(cfg['key'], validate=True)) == 32):
    sys.exit(1)
PY
# Detect the factual installed version and bind rollback to it (never assume).
original=$(sha256sum "$app/SHA256SUMS" | cut -d' ' -f1)
case "$original" in
    8e1f4ce1dd491f1119e8f535c003784e36ec66f796f8ea89b297af218312e210)
        baseline_version='2.5.6.2 RC'; baseline_sha=0774083d7dea492fcc6c256dae2855ca7dc066a4
        old_runtime=/opt/journal-runtime-2.5.6.2 ;;
    5277addae68ec2a53e41856890ded27cd18f88d2ab09b75d26d2d4b7226f07db)
        baseline_version='2.5.7 RC'; baseline_sha=a805021fcb98281419248769ed8a89caee4761cc
        old_runtime=/opt/journal-runtime-2.5.7 ;;
    bababc840e36dba834df93a29a8391ac275b9934b950e8f7653c2a21117aa0e5)
        baseline_version='2.5.7.1 RC'; baseline_sha=45c3d5bffafaefbee632fb11efbd954a876c46f3
        old_runtime=/opt/journal-runtime-2.5.7.1 ;;
    7f6ec60ed4a96b47520449341e7384a06c63fb69b717d7384adc6da89fe7bb46)
        baseline_version='2.5.8 RC'; baseline_sha=4614eef29a6cc4cfda619fbd2df3ce5be60b6ded
        old_runtime=/opt/journal-runtime-2.5.8 ;;
    *) echo "UNSUPPORTED_INSTALLED_MANIFEST: $original" >&2; exit 1 ;;
esac
[[ -x $old_runtime/bin/python ]] || { echo "PREVIOUS_RUNTIME_MISSING: $old_runtime" >&2; exit 1; }
# Verify existing production code exactly matches one approved baseline.
validate "$app" "$original"
# Candidate stage itself must be complete and internally consistent.
/usr/bin/python3 -IB "$controller" validate --source "$stage"

if [[ ! -e $runtime ]]; then
    ( umask 022; /usr/bin/python3 -I -m venv "$runtime" )
fi
trusted "$runtime"
[[ -z $(find "$runtime" \( ! -user root -o \( ! -type l -a -perm /022 \) \) -print -quit) ]]
while IFS= read -r -d '' link; do trusted "$(realpath "$link")"; done < <(find "$runtime" -type l -print0)
( umask 022; env -i PATH="$PATH" HOME=/root "$py" -IB -m pip install --disable-pip-version-check -r "$stage/requirements.lock" )
( umask 022; env -i PATH="$PATH" HOME=/root "$py" -IB -m pip install --disable-pip-version-check --no-deps --require-hashes -r "$stage/requirements-story.lock" )
runuser -u journal -- "$py" -IB -c 'import telethon,segno,httpx,cryptography'
"$py" -IB "$stage/ops/search_model_assets.py" --registry "$stage/search_models.json"
runuser -u journal -- "$py" -IB "$stage/ops/check_search_model.py"
runuser -u journal -- "$py" -IB "$stage/ops/deployment_smoke.py"
/usr/bin/python3 -IB "$stage/ops/preflight_2451.py" --app "$app" --stage "$stage" --backup "$root"

work=$(mktemp -d "$root/rc2581-XXXXXXXX")
echo "RC2581_ROLLBACK_DIR=$work"
cp "$receipt" "$work/installed.json"
# The source commit is optional metadata supplied by the owner command; the
# manifest SHA-256 is always calculated from the verified stage itself.
printf '%s\n' "${JOURNAL_RELEASE_COMMIT:-unknown}" > "$work/commit"
printf '%s\n' "$original" > "$work/previous_manifest"
printf '%s\n' "$baseline_version" > "$work/previous_version"
printf '%s\n' "$old_runtime" > "$work/old_runtime"
/usr/bin/python3 -I - "$stage/SHA256SUMS" "$work/manifest" <<'PY'
import hashlib, sys
h = hashlib.sha256(open(sys.argv[1], 'rb').read()).hexdigest()
open(sys.argv[2], 'w', encoding='utf-8').write(h)
PY
manifest=$(cat "$work/manifest")
snapshot() {
output=$("$py" -IB "$stage/ops/backup_application.py" --app "$app" --service "$unit" --recipient "$recipient")
backup=$(printf '%s\n' "$output" | grep -E '^/var/backups/telegram-journal/application-[^/]+\.tar\.gz\.age$')
[[ -f $backup && ! -L $backup ]]
"$py" -IB "$stage/ops/deployment_receipt_2511.py" --verify-backup "$backup"
echo "$backup" > "$work/backup"
}
sqlite_and_vault
snapshot
cp "$work/backup" "$work/online_backup"
trap 'restore' ERR INT TERM

systemctl stop "$unit"
[[ $(systemctl show "$unit" -p MainPID --value) == 0 ]]
sqlite_and_vault
snapshot
validate "$app" "$original"
/usr/bin/python3 -IB "$controller" install --source "$stage" --app "$app" --previous "$work/code"
validate "$app" "$manifest"
runuser -u journal -- "$py" -IB "$stage/ops/migrate_258.py" --app "$app"
runuser -u journal -- "$py" -IB "$stage/ops/migrate_258.py" --app "$app"
cat > "$work/release2581.conf" <<'EOF'
[Unit]
Description=Telegram Journal 2.5.8.1 RC
[Service]
LoadCredential=journal-story:/etc/telegram-journal/story.json
StateDirectory=telegram-journal-stories
StateDirectoryMode=0700
ExecStart=
ExecStart=/opt/journal-runtime-2.5.8.1/bin/python /opt/telegram-journal/app/bot_22_experimental.py
EOF
install -m 644 "$work/release2581.conf" "$drop"
# Old drop-ins remain untouched so rollback needs no synthetic config writes;
# this drop-in sorts after them (zzz-zz-) and owns the candidate ExecStart.
systemctl daemon-reload
health candidate
stability
sqlite_and_vault
queues_ok
# Explicit config/queue/Vault/smoke checks after candidate is healthy.
runuser -u journal -- "$py" -IB "$stage/ops/deployment_smoke.py"
[[ -d /var/lib/telegram-journal-stories && $(stat -c %U:%G /var/lib/telegram-journal-stories) == journal:journal && $(stat -c %a /var/lib/telegram-journal-stories) == 700 ]]
cmp -s "$work/installed.json" "$receipt" || { echo 'installed.json changed unexpectedly' >&2; false; }
/usr/bin/python3 -I - "$work/result.json" "$manifest" "$backup" "$work" "$baseline_version" <<'PY'
import json, sys, time
target, manifest, backup, work, previous = sys.argv[1:]
value = {
    "format": 1,
    "result": "INSTALLED_PENDING_LIVE_QA",
    "release_version": "2.5.8.1 RC",
    "previous_version": previous,
    "commit": open(work+"/commit").read().strip(),
    "environment": "production",
    "manifest_sha256": manifest,
    "backup": backup,
    "rollback_directory": work,
    "installed_json_unchanged": True,
    "deployment_verified": False,
    "announcement_enabled": False,
    "finished_at": int(time.time()),
    "checks": ["preflight", "manifest", "backup", "backup_verified", "health", "recovery_gate", "stability", "sqlite", "vault", "queues", "migration_idempotent", "smoke"],
}
open(target, "w", encoding="utf-8").write(json.dumps(value, ensure_ascii=False, sort_keys=True) + "\n")
PY
chmod 600 "$work/result.json"
echo "RC2581_ROLLBACK_DIR=$work"
echo "RC2581_BACKUP=$backup"
trap - ERR INT TERM
echo "RC2581_RESULT=$work/result.json"
echo RC2581_INSTALLED_PENDING_LIVE_QA
