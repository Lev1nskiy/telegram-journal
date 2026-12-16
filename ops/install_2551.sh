#!/bin/bash
# Только защищённая копия, проверенная оператором по контрольной сумме.
# Режимы: install (все gates PASS), install-controlled (Live QA после установки,
# отдельная root-owned policy, без DEPLOYMENT_VERIFIED до PASS), rollback.
set -Eeuo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
unset PYTHONPATH PYTHONHOME BASH_ENV ENV CDPATH
umask 077
stage=/opt/telegram-journal-releases/2.5.5.1
app=/opt/telegram-journal/app
runtime=/opt/journal-runtime-2.5.5.1
py=$runtime/bin/python
unit=telegram-journal.service
root=/var/backups/telegram-journal-code
receipt=/var/lib/telegram-journal-deployments/installed.json
baseline=3266e29099a6873053cc36ed3e444fcc79c2ecc9
original=e18a8a67598ec30bd92a40215e22e0621e9b97d308d975323fa59792fcfc92c3
controller=$stage/ops/release_files.py
drop=/etc/systemd/system/telegram-journal.service.d/zzz-2.5.5.1.conf
[[ $EUID == 0 && $(realpath "$0") == "$stage/ops/install_2551.sh" && $# == 2 ]]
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
trusted "$receipt"
trusted "$(realpath /usr/bin/python3)"
exec 9>"$root/update.lock"
flock -n 9
validate() {
    [[ $(sha256sum "$1/SHA256SUMS" | cut -d' ' -f1) == "$2" ]] || return 1
    /usr/bin/python3 -IB "$controller" validate --source "$1"
}
identity() {
    /usr/bin/python3 -I -c 'import json,sys;d=json.load(open(sys.argv[1]));sys.exit((d["environment"],d["release_commit"],d["manifest_sha256"])!=("production",sys.argv[2],sys.argv[3]))' "$receipt" "$1" "$2"
}
controlled_pending() {
    [[ -f $work/controlled.json ]] || return 1
    /usr/bin/python3 -I -c 'import json,sys,pathlib;d=json.loads(pathlib.Path(sys.argv[1]).read_bytes());sys.exit((d["type"],d["release_commit"],d["manifest_sha256"],d["rollback_on_failure"])!=("CONTROLLED_INSTALL_PENDING_LIVE_QA",sys.argv[2],sys.argv[3],True))' \
        "$work/controlled.json" "$(cat "$work/commit")" "$(cat "$work/manifest")"
}
rollback_guard() {
    if controlled_pending; then
        # До фиксации Live QA receipt ещё указывает на baseline, после — на новый SHA.
        if ! identity "$baseline" "$original"; then
            identity "$(cat "$work/commit")" "$(cat "$work/manifest")"
        fi
    else
        identity "$(cat "$work/commit")" "$(cat "$work/manifest")"
    fi
}
health() {
    systemctl start "$unit"
    systemctl is-active --quiet "$unit"
    /usr/bin/python3 -IB "$stage/ops/recovery_gate_2503.py" --app "$app" --unit "$unit" --output "$work/$1.json"
    /usr/bin/python3 -I -c 'import json,sys;sys.exit(json.load(open(sys.argv[1])).get("fully_recovered") is not True)' "$work/$1.json"
}
restore() {
    trap - ERR INT TERM
    systemctl stop "$unit"
    [[ $(systemctl show "$unit" -p MainPID --value) == 0 ]]
    runuser -u journal -- /opt/journal-runtime-2.5.5/bin/python -IB "$stage/ops/prepare_rollback_2511.py" --app "$app" --previous-version '2.5.5 RC'
    if [[ -f $work/code/rollback.json ]]; then
        /usr/bin/python3 -IB "$controller" rollback --app "$app" --previous "$work/code"
    fi
    validate "$app" "$original"
    if [[ -f $drop ]]; then
        cmp "$work/release2551.conf" "$drop"
        unlink "$drop"
        systemctl daemon-reload
    fi
    install -m 644 "$work/installed.json" "$receipt.rc2551-tmp"
    mv -T "$receipt.rc2551-tmp" "$receipt"
    health restored
    if [[ -f $work/controlled.json ]]; then
        mv "$work/controlled.json" "$work/controlled.rolled-back.json"
    fi
    echo RC2551_ROLLED_BACK
}
if [[ $1 == rollback ]]; then
    work=$2
    [[ $work =~ ^/var/backups/telegram-journal-code/rc2551-[a-zA-Z0-9]{8}$ ]]
    tree "$work"
    [[ -f $work/code/rollback.json ]]
    rollback_guard
    validate "$app" "$(cat "$work/manifest")"
    restore
    exit 0
fi
mode=$1
[[ ($mode == install || $mode == install-controlled) && $2 =~ ^age1[a-z0-9]{58}$ ]]
if [[ $mode == install ]]; then
    policy=/etc/telegram-journal/release-2551-approval.json
else
    policy=/etc/telegram-journal/release-2551-controlled-approval.json
fi
trusted "$policy"
[[ $(stat -c %a "$policy") == 600 ]]
bundle=/opt/telegram-journal-releases/2.5.5.1-review
tree "$bundle"
if [[ $mode == install ]]; then
read -r commit manifest < <(/usr/bin/python3 -I -c '
import json,sys,re,time,hashlib,zipfile,pathlib
p=json.loads(pathlib.Path(sys.argv[1]).read_bytes())
if not (p["baseline"]==sys.argv[2] and p["status"]=="READY_TO_DEPLOY" and p["story_enabled"] is True
        and p["story_scope"]=="qr_no_2fa_only" and p["memory_gate"]=="PASS"
        and p["linux_qa"]=="PASS" and time.time()<p["expires_at"] and re.fullmatch("[0-9a-f]{40}",p["commit"])
        and re.fullmatch("[0-9a-f]{64}",p["manifest_sha256"])):sys.exit(1)
base=pathlib.Path(sys.argv[3])
stage=pathlib.Path(sys.argv[4])
raw=(base/"evidence.json").read_bytes()
if hashlib.sha256(raw).hexdigest()!=p["evidence_sha256"]:sys.exit(1)
e=json.loads(raw)
if e["commit"]!=p["commit"] or e["manifest_sha256"]!=p["manifest_sha256"] or e["baseline"]!=sys.argv[2]:sys.exit(1)
if e.get("story_scope")!="qr_no_2fa_only":sys.exit(1)
mandatory={"regression","memory","lifecycle","manifest","security","qr_login","qr_login_2fa",
           "account_isolation","qr_expiration","authorization_cancellation","authorization_revocation",
           "restart_recovery","story_live","story_delivery","emoji_clients","backup","restore",
           "migration","rollback","reinstall"}
optional={"voice_quality","digest_quality"}
checks=e["checks"]
if not mandatory|optional <= checks.keys():sys.exit(1)
if any(checks[k]!="PASS" for k in checks.keys()-optional):sys.exit(1)
deferred=sorted(k for k in optional if checks[k]!="PASS")
if any(checks[k]!="NOT_VERIFIED" for k in deferred):sys.exit(1)
if any(sorted(x.get("deferred_noncritical",[]))!=deferred for x in (p,e)):sys.exit(1)
source=base/"source.zip"
if hashlib.sha256(source.read_bytes()).hexdigest()!=e["source_sha256"]:sys.exit(1)
with zipfile.ZipFile(source) as z:
    files=[f.filename for f in z.infolist() if not f.is_dir()]
    if len(files)!=len(set(files)) or z.comment.decode()!=p["commit"]:sys.exit(1)
    if set(files)!={q.relative_to(stage).as_posix() for q in stage.rglob("*") if q.is_file()}:sys.exit(1)
    for name in files:
        if (stage/name).read_bytes()!=z.read(name):sys.exit(1)
print(p["commit"],p["manifest_sha256"])' "$policy" "$baseline" "$bundle" "$stage")
else
read -r commit manifest < <(/usr/bin/python3 -I -c '
import json,sys,re,time,hashlib,zipfile,pathlib
p=json.loads(pathlib.Path(sys.argv[1]).read_bytes())
now=time.time()
pending={"qr_login","qr_login_2fa","account_isolation","qr_expiration",
         "authorization_cancellation","authorization_revocation","restart_recovery",
         "story_live","story_delivery","emoji_clients"}
if not (p["baseline"]==sys.argv[2] and p["status"]=="CONTROLLED_INSTALL_2551"
        and p["mode"]=="install_then_live_qa" and p["story_enabled"] is True
        and p["story_scope"]=="qr_no_2fa_only" and p["memory_gate"]=="PASS"
        and p["linux_qa"]=="PASS" and p["rollback_on_failure"] is True
        and p["no_announcement"] is True
        and type(p["expires_at"]) in (int,float) and now<p["expires_at"]
        and type(p["live_qa_deadline"]) in (int,float)
        and now<p["live_qa_deadline"] and p["live_qa_deadline"]<=p["expires_at"]
        and re.fullmatch("[0-9a-f]{40}",p["commit"])
        and re.fullmatch("[0-9a-f]{64}",p["manifest_sha256"])
        and re.fullmatch("[0-9a-f]{64}",p["evidence_sha256"])
        and isinstance(p["pending_live_qa"],list)
        and all(isinstance(x,str) for x in p["pending_live_qa"])
        and sorted(set(p["pending_live_qa"]))==sorted(pending)):sys.exit(1)
base=pathlib.Path(sys.argv[3])
stage=pathlib.Path(sys.argv[4])
raw=(base/"evidence.json").read_bytes()
if hashlib.sha256(raw).hexdigest()!=p["evidence_sha256"]:sys.exit(1)
e=json.loads(raw)
if e["commit"]!=p["commit"] or e["manifest_sha256"]!=p["manifest_sha256"] or e["baseline"]!=sys.argv[2]:sys.exit(1)
if e.get("story_scope")!="qr_no_2fa_only":sys.exit(1)
mandatory={"regression","memory","lifecycle","manifest","security","qr_login","qr_login_2fa",
           "account_isolation","qr_expiration","authorization_cancellation","authorization_revocation",
           "restart_recovery","story_live","story_delivery","emoji_clients","backup","restore",
           "migration","rollback","reinstall"}
optional={"voice_quality","digest_quality"}
checks=e["checks"]
if not mandatory|optional <= checks.keys():sys.exit(1)
if any(checks[k]!="PASS" for k in mandatory-pending):sys.exit(1)
if any(checks[k]!="NOT_VERIFIED" for k in pending):sys.exit(1)
deferred=sorted(k for k in optional if checks[k]!="PASS")
if any(checks[k]!="NOT_VERIFIED" for k in deferred):sys.exit(1)
if any(sorted(x.get("deferred_noncritical",[]))!=deferred for x in (p,e)):sys.exit(1)
source=base/"source.zip"
if hashlib.sha256(source.read_bytes()).hexdigest()!=e["source_sha256"]:sys.exit(1)
with zipfile.ZipFile(source) as z:
    files=[f.filename for f in z.infolist() if not f.is_dir()]
    if len(files)!=len(set(files)) or z.comment.decode()!=p["commit"]:sys.exit(1)
    if set(files)!={q.relative_to(stage).as_posix() for q in stage.rglob("*") if q.is_file()}:sys.exit(1)
    for name in files:
        if (stage/name).read_bytes()!=z.read(name):sys.exit(1)
print(p["commit"],p["manifest_sha256"])' "$policy" "$baseline" "$bundle" "$stage")
fi
identity "$baseline" "$original"
validate "$stage" "$manifest"
validate "$app" "$original"
trusted "$(dirname "$drop")"
[[ ! -e $drop && ! -L $drop ]]
trusted /opt
config=/etc/telegram-journal/story.json
trusted "$config"
[[ $(stat -c %a "$config") == 600 ]]
/usr/bin/python3 -I - "$config" <<'PY'
import sys,json,re,base64
cfg=json.load(open(sys.argv[1]))
if not (type(cfg['api_id']) is int and cfg['api_id']>0 and re.fullmatch('[a-f0-9]{32}',cfg['api_hash']) and len(base64.b64decode(cfg['key'],validate=True))==32):sys.exit(1)
PY
if [[ ! -e $runtime ]]; then
    ( umask 022; /usr/bin/python3 -I -m venv "$runtime" )
fi
trusted "$runtime"
[[ -z $(find "$runtime" \( ! -user root -o \( ! -type l -a -perm /022 \) \) -print -quit) ]]
while IFS= read -r -d '' link; do trusted "$(realpath "$link")"; done < <(find "$runtime" -type l -print0)
( umask 022; env -i PATH="$PATH" HOME=/root "$py" -IB -m pip install --disable-pip-version-check -r "$stage/requirements.lock" )
( umask 022; env -i PATH="$PATH" HOME=/root "$py" -IB -m pip install --disable-pip-version-check --no-deps --require-hashes -r "$stage/requirements-story.lock" )
runuser -u journal -- "$py" -IB -c 'import telethon,segno'
"$py" -IB "$stage/ops/search_model_assets.py" --registry "$stage/search_models.json"
runuser -u journal -- "$py" -IB "$stage/ops/check_search_model.py"
runuser -u journal -- "$py" -IB "$stage/ops/deployment_smoke.py"
systemctl is-active --quiet "$unit"
/usr/bin/python3 -IB "$stage/ops/preflight_2451.py" --app "$app" --stage "$stage" --backup "$root"
work=$(mktemp -d "$root/rc2551-XXXXXXXX")
echo "RC2551_ROLLBACK_DIR=$work"
cp "$receipt" "$work/installed.json"
echo "$commit" > "$work/commit"
echo "$manifest" > "$work/manifest"
output=$("$py" -IB "$stage/ops/backup_application.py" --app "$app" --service "$unit" --recipient "$2")
backup=$(printf '%s\n' "$output" | grep -E '^/var/backups/telegram-journal/application-[^/]+\.tar\.gz\.age$')
[[ -f $backup && ! -L $backup ]]
"$py" -IB "$stage/ops/deployment_receipt_2511.py" --verify-backup "$backup"
echo "$backup" > "$work/backup"
trap 'restore; exit 1' ERR INT TERM
systemctl stop "$unit"
[[ $(systemctl show "$unit" -p MainPID --value) == 0 ]]
validate "$app" "$original"
/usr/bin/python3 -IB "$controller" install --source "$stage" --app "$app" --previous "$work/code"
validate "$app" "$manifest"
runuser -u journal -- "$py" -IB "$stage/ops/migrate_251.py" --app "$app"
cat > "$work/release2551.conf" <<'EOF'
[Unit]
Description=Telegram Journal 2.5.5.1 RC
[Service]
LoadCredential=journal-story:/etc/telegram-journal/story.json
StateDirectory=telegram-journal-stories
StateDirectoryMode=0700
ExecStart=
ExecStart=/opt/journal-runtime-2.5.5.1/bin/python /opt/telegram-journal/app/bot_22_experimental.py
EOF
install -m 644 "$work/release2551.conf" "$drop"
systemctl daemon-reload
health candidate
/usr/bin/python3 -I -c 'import json,sys;d=json.load(open(sys.argv[1]))["story_insights"];sys.exit(d["enabled"] is not True or d["running"] is not True)' "$app/.journal-health.json"
if [[ $mode == install ]]; then
    "$py" -IB "$stage/ops/deployment_receipt_2511.py" --app "$app" --backup "$backup" --commit "$commit" --previous-version '2.5.5 RC' --environment production --no-announcement
    identity "$commit" "$manifest"
    trap - ERR INT TERM
    echo RC2551_DEPLOYED
else
    /usr/bin/python3 -I - "$policy" "$work/controlled.json" "$commit" "$manifest" "$backup" <<'PY'
import hashlib
import json
import os
import sys
import time

policy, record, commit, manifest, backup = sys.argv[1:]
raw = open(policy, "rb").read()
p = json.loads(raw)
sidecar = open(backup + ".sha256", encoding="ascii").read().split()
value = {
    "format": 1,
    "type": "CONTROLLED_INSTALL_PENDING_LIVE_QA",
    "release_version": "2.5.5.1 RC",
    "release_commit": commit,
    "previous_version": "2.5.5 RC",
    "environment": "production",
    "installed_at": int(time.time()),
    "manifest_sha256": manifest,
    "backup": backup,
    "backup_sha256": sidecar[0],
    "policy": policy,
    "policy_sha256": hashlib.sha256(raw).hexdigest(),
    "evidence_sha256": p["evidence_sha256"],
    "pending_live_qa": sorted(p["pending_live_qa"]),
    "live_qa_deadline": p["live_qa_deadline"],
    "expires_at": p["expires_at"],
    "rollback_on_failure": True,
    "announcement_enabled": False,
}
fd = os.open(record, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
with os.fdopen(fd, "w", encoding="utf-8") as output:
    output.write(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n")
PY
    trap - ERR INT TERM
    echo "RC2551_ROLLBACK_DIR=$work"
    echo "RC2551_BACKUP=$backup"
    echo "RC2551_CONTROLLED_PENDING=$work/controlled.json"
    echo RC2551_CONTROLLED_INSTALLED
fi
