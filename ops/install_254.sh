#!/bin/bash
# Только защищённая копия, проверенная оператором по контрольной сумме.
set -Eeuo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
unset PYTHONPATH PYTHONHOME BASH_ENV ENV CDPATH
umask 077
stage=/opt/telegram-journal-releases/2.5.4
app=/opt/telegram-journal/app
runtime=/opt/journal-runtime-2.5.4
py=$runtime/bin/python
unit=telegram-journal.service
root=/var/backups/telegram-journal-code
receipt=/var/lib/telegram-journal-deployments/installed.json
baseline=60dd3033153e805517ef7a683a35b2e5337f8613
original=26a0668f2ad4396be28a1969f30670a3145098e21b1ebec30b48ec7c933fdf5e
controller=$stage/ops/release_files.py
drop=/etc/systemd/system/telegram-journal.service.d/zzz-2.5.4.conf
[[ $EUID == 0 && $(realpath "$0") == "$stage/ops/install_254.sh" && $# == 2 ]]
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
    runuser -u journal -- /opt/journal-runtime-2.5.3/bin/python -IB "$stage/ops/prepare_rollback_2511.py" --app "$app" --previous-version '2.5.3 RC'
    if [[ -f $work/code/rollback.json ]]; then
        /usr/bin/python3 -IB "$controller" rollback --app "$app" --previous "$work/code"
    fi
    validate "$app" "$original"
    if [[ -f $drop ]]; then
        cmp "$work/release254.conf" "$drop"
        unlink "$drop"
        systemctl daemon-reload
    fi
    install -m 644 "$work/installed.json" "$receipt.rc254-tmp"
    mv -T "$receipt.rc254-tmp" "$receipt"
    health restored
    echo RC254_ROLLED_BACK
}
if [[ $1 == rollback ]]; then
    work=$2
    [[ $work =~ ^/var/backups/telegram-journal-code/rc254-[a-zA-Z0-9]{8}$ ]]
    tree "$work"
    [[ -f $work/code/rollback.json ]]
    identity "$(cat "$work/commit")" "$(cat "$work/manifest")"
    validate "$app" "$(cat "$work/manifest")"
    restore
    exit 0
fi
[[ $1 == install && $2 =~ ^age1[a-z0-9]{58}$ ]]
policy=/etc/telegram-journal/release-254-approval.json
trusted "$policy"
[[ $(stat -c %a "$policy") == 600 ]]
bundle=/opt/telegram-journal-releases/2.5.4-review
tree "$bundle"
read -r commit manifest < <(/usr/bin/python3 -I -c '
import json,sys,re,time,hashlib,zipfile,pathlib
p=json.load(open(sys.argv[1]))
if not (p["baseline"]==sys.argv[2] and p["status"]=="READY_TO_DEPLOY" and p["story_enabled"] is False and p["memory_gate"]=="PASS"
        and p["linux_qa"]=="PASS" and time.time()<p["expires_at"] and re.fullmatch("[0-9a-f]{40}",p["commit"])
        and re.fullmatch("[0-9a-f]{64}",p["manifest_sha256"])):sys.exit(1)
base=pathlib.Path(sys.argv[3])
stage=pathlib.Path(sys.argv[4])
raw=(base/"evidence.json").read_bytes()
if hashlib.sha256(raw).hexdigest()!=p["evidence_sha256"]:sys.exit(1)
e=json.loads(raw)
if e["commit"]!=p["commit"] or e["manifest_sha256"]!=p["manifest_sha256"] or e["baseline"]!=sys.argv[2]:sys.exit(1)
if any(e["checks"].get(k)!="PASS" for k in ("regression","memory","lifecycle","manifest")):sys.exit(1)
source=base/"source.zip"
if hashlib.sha256(source.read_bytes()).hexdigest()!=e["source_sha256"]:sys.exit(1)
with zipfile.ZipFile(source) as z:
    files=[f.filename for f in z.infolist() if not f.is_dir()]
    if len(files)!=len(set(files)) or z.comment.decode()!=p["commit"]:sys.exit(1)
    if set(files)!={q.relative_to(stage).as_posix() for q in stage.rglob("*") if q.is_file()}:sys.exit(1)
    for name in files:
        if (stage/name).read_bytes()!=z.read(name):sys.exit(1)
print(p["commit"],p["manifest_sha256"])' "$policy" "$baseline" "$bundle" "$stage")
identity "$baseline" "$original"
validate "$stage" "$manifest"
validate "$app" "$original"
trusted "$(dirname "$drop")"
[[ ! -e $drop && ! -L $drop ]]
trusted /opt
if [[ ! -e $runtime ]]; then
    ( umask 022; /usr/bin/python3 -I -m venv "$runtime" )
fi
trusted "$runtime"
[[ -z $(find "$runtime" \( ! -user root -o \( ! -type l -a -perm /022 \) \) -print -quit) ]]
while IFS= read -r -d '' link; do trusted "$(realpath "$link")"; done < <(find "$runtime" -type l -print0)
( umask 022; env -i PATH="$PATH" HOME=/root "$py" -IB -m pip install --disable-pip-version-check -r "$stage/requirements.lock" )
"$py" -IB "$stage/ops/search_model_assets.py" --registry "$stage/search_models.json"
runuser -u journal -- "$py" -IB "$stage/ops/check_search_model.py"
runuser -u journal -- "$py" -IB "$stage/ops/deployment_smoke.py"
systemctl is-active --quiet "$unit"
/usr/bin/python3 -IB "$stage/ops/preflight_2451.py" --app "$app" --stage "$stage" --backup "$root"
work=$(mktemp -d "$root/rc254-XXXXXXXX")
echo "RC254_ROLLBACK_DIR=$work"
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
cat > "$work/release254.conf" <<'EOF'
[Unit]
Description=Telegram Journal 2.5.4 RC
[Service]
ExecStart=
ExecStart=/opt/journal-runtime-2.5.4/bin/python /opt/telegram-journal/app/bot_22_experimental.py
EOF
install -m 644 "$work/release254.conf" "$drop"
systemctl daemon-reload
health candidate
/usr/bin/python3 -I -c 'import json,sys;d=json.load(open(sys.argv[1]))["story_insights"];sys.exit(d["enabled"] is not False)' "$app/.journal-health.json"
"$py" -IB "$stage/ops/deployment_receipt_2511.py" --app "$app" --backup "$backup" --commit "$commit" --previous-version '2.5.3 RC' --environment production --no-announcement
identity "$commit" "$manifest"
trap - ERR INT TERM
echo RC254_DEPLOYED
