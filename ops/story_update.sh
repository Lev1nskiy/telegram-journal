#!/bin/bash
# Только защищённая копия, проверенная оператором по контрольной сумме.
set -Eeuo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
unset PYTHONPATH PYTHONHOME BASH_ENV ENV CDPATH
umask 077
stage=/opt/telegram-journal-releases/story-253
app=/opt/telegram-journal/app
py=/opt/journal-runtime-2.5.3/bin/python
unit=telegram-journal.service
root=/var/backups/telegram-journal-code
receipt=/var/lib/telegram-journal-deployments/installed.json
baseline=60dd3033153e805517ef7a683a35b2e5337f8613
original=26a0668f2ad4396be28a1969f30670a3145098e21b1ebec30b48ec7c933fdf5e
controller=$stage/ops/release_files.py
drop=/etc/systemd/system/telegram-journal.service.d/zz-story-253.conf
config=/etc/telegram-journal/story.json
deps=/opt/journal-story-deps-253
[[ $EUID == 0 && $(realpath "$0") == "$stage/ops/story_update.sh" && $# == 2 ]]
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
trusted "$(realpath "$py")"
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
    runuser -u journal -- "$py" -IB "$stage/ops/prepare_rollback_2511.py" --app "$app" --previous-version '2.5.3 RC'
    if [[ -f $work/code/rollback.json ]]; then
        /usr/bin/python3 -IB "$controller" rollback --app "$app" --previous "$work/code"
    fi
    validate "$app" "$original"
    if [[ -f $drop ]]; then
        cmp "$work/story.conf" "$drop"
        unlink "$drop"
        systemctl daemon-reload
    fi
    install -m 644 "$work/installed.json" "$receipt.story-tmp"
    mv -T "$receipt.story-tmp" "$receipt"
    health restored
    echo STORY_ROLLED_BACK
}
if [[ $1 == rollback ]]; then
    work=$2
    [[ $work =~ ^/var/backups/telegram-journal-code/story-[a-zA-Z0-9]{8}$ ]]
    tree "$work"
    [[ -f $work/code/rollback.json ]]
    identity "$(cat "$work/commit")" "$(cat "$work/manifest")"
    validate "$app" "$(cat "$work/manifest")"
    restore
    exit 0
fi
if [[ $1 == probe ]]; then
    [[ $2 =~ ^[0-9a-f]{64}$ ]]
    manifest=$2
else
[[ $1 == install && $2 =~ ^age1[a-z0-9]{58}$ ]]
policy=/etc/telegram-journal/story-approval.json
trusted "$policy"
read -r commit manifest < <(/usr/bin/python3 -I -c '
import json,sys,re,time
p=json.load(open(sys.argv[1]))
if not (p["baseline"]==sys.argv[2] and p["status"]=="READY_TO_DEPLOY" and p["live_read"]=="LIVE_READ_OK"
        and p["linux_qa"]=="PASS" and time.time()<p["expires_at"] and re.fullmatch("[0-9a-f]{40}",p["commit"])
        and re.fullmatch("[0-9a-f]{64}",p["manifest_sha256"])):sys.exit(1)
print(p["commit"],p["manifest_sha256"])' "$policy" "$baseline")
fi
identity "$baseline" "$original"
validate "$stage" "$manifest"
validate "$app" "$original"
trusted "$config"
[[ $(stat -c %a "$config") == 600 && -f $config && ! -e $drop && ! -L $drop ]]
trusted "$(dirname "$drop")"
if [[ ! -e $deps ]]; then
    build=$(mktemp -d /opt/journal-story-build-XXXXXXXX)
    ( umask 022; env -i PATH="$PATH" HOME=/root "$py" -IB -m pip install --disable-pip-version-check --no-deps --require-hashes --no-compile --target "$build" -r "$stage/requirements-story.lock" )
    chmod 755 "$build"
    cp "$stage/requirements-story.lock" "$build/requirements-story.lock"
    mv -T "$build" "$deps"
fi
tree "$deps"
cmp "$stage/requirements-story.lock" "$deps/requirements-story.lock"
runuser -u journal -- "$py" -IB -c 'import sys;sys.path.append("/opt/journal-story-deps-253");import telethon,segno'
if [[ $1 == probe ]]; then
    exec systemd-run --quiet --pty --wait --collect -p User=journal -p PrivateTmp=yes -p ProtectSystem=strict -p NoNewPrivileges=yes -p "LoadCredential=journal-story:$config" "$py" -IB "$stage/ops/story_probe.py"
fi
systemctl is-active --quiet "$unit"
/usr/bin/python3 -IB "$stage/ops/preflight_2451.py" --app "$app" --stage "$stage" --backup "$root"
work=$(mktemp -d "$root/story-XXXXXXXX")
echo "STORY_ROLLBACK_DIR=$work"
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
cat > "$work/story.conf" <<'EOF'
[Service]
LoadCredential=journal-story:/etc/telegram-journal/story.json
StateDirectory=telegram-journal-stories
StateDirectoryMode=0700
EOF
install -m 644 "$work/story.conf" "$drop"
systemctl daemon-reload
health candidate
/usr/bin/python3 -I -c 'import json,sys;d=json.load(open(sys.argv[1]))["story_insights"];sys.exit(not (d["enabled"] and d["running"]))' "$app/.journal-health.json"
"$py" -IB "$stage/ops/deployment_receipt_2511.py" --app "$app" --backup "$backup" --commit "$commit" --previous-version '2.5.3 RC' --environment production --no-announcement
identity "$commit" "$manifest"
trap - ERR INT TERM
echo STORY_DEPLOYED
