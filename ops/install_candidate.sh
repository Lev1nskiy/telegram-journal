#!/usr/bin/env bash
# Execute only the reviewed root-owned release copy; never trust journal's runtime.
set -Eeuo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
unset PYTHONPATH PYTHONHOME BASH_ENV ENV CDPATH
umask 077
(( EUID == 0 )) || { echo 'Run the protected copy with sudo.' >&2; exit 1; }
app=/opt/telegram-journal/app
unit=telegram-journal.service
stage=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
runtime=/opt/journal-runtime-2.4.2
controller=$stage/ops/release_files.py

# Fail before invoking ANY release Python or application interpreter. Check all
# ancestors as well as the tree, including symlink destinations in a venv.
trusted_path() {
    local path
    path=$(readlink -f -- "$1")
    while [[ $path != / ]]; do
        [[ $(stat -c %u -- "$path") == 0 ]] || return 1
        (( (8#$(stat -c %a -- "$path") & 8#022) == 0 )) || return 1
        path=$(dirname -- "$path")
    done
}
trusted_tree() {
    trusted_path "$1" || return 1
    [[ -z $(find "$1" \( ! -user root -o \( ! -type l -a -perm /022 \) \) -print -quit) ]] || return 1
    while IFS= read -r -d '' link; do trusted_path "$link" || return 1; done < <(find "$1" -type l -print0)
}
trusted_tree "$stage" || { echo 'Release and every parent must be root-owned and not group/world writable. Use /opt/telegram-journal-releases/2.4.2.' >&2; exit 1; }
trusted_path /usr/bin/python3 || exit 1
mkdir -p -m 700 /var/backups/telegram-journal-code
trusted_tree /var/backups/telegram-journal-code || exit 1
exec 9>/var/backups/telegram-journal-code/update.lock
flock -n 9 || { echo 'Another update is running.' >&2; exit 1; }

restore_unit() {
    if [[ -f $previous/../unit-before.conf ]]; then
        install -m 644 "$previous/../unit-before.conf" /etc/systemd/system/telegram-journal.service.d/99-journal-runtime.conf
    else
        rm -f /etc/systemd/system/telegram-journal.service.d/99-journal-runtime.conf
    fi
    systemctl daemon-reload
}
if [[ ${1:-} == --rollback ]]; then
    previous=${2:?Supply the exact code rollback directory}
    [[ $previous == /var/backups/telegram-journal-code/*/code && -f $previous/rollback.json ]]
    trusted_tree "$(dirname -- "$previous")" || exit 1
    # Never roll back while encrypted, acknowledged input still awaits processing.
    runuser -u journal -- /usr/bin/python3 -I "$stage/ops/check_inbox.py" "$app"
    systemctl stop "$unit"
    runuser -u journal -- /usr/bin/python3 -I "$stage/ops/check_inbox.py" "$app" || { systemctl start "$unit"; exit 1; }
    /usr/bin/python3 -I "$previous/../controller.py" rollback --app "$app" --previous "$previous"
    restore_unit
    systemctl start "$unit"
    echo 'Previous code and runtime selection restored. Current databases and keys retained.'
    exit
fi
recipient=${1:?Supply a public age1... backup recipient}
[[ $recipient == age1* ]]
[[ $(systemctl show "$unit" -p WorkingDirectory --value) == "$app" ]]
[[ $(systemctl show "$unit" -p User --value) == journal ]]
systemctl is-active --quiet "$unit"
command -v age >/dev/null
/usr/bin/python3 -I "$controller" validate --source "$stage"
# Compare all published 2.4.1 files, not just a version string or local Git HEAD.
( cd "$app"; /usr/bin/sha256sum --quiet -c "$stage/ops/baseline_2_4_1.sha256" )

# A fresh protected runtime is used for root backup helpers and the journal
# service alike. No code from /opt/telegram-journal/.venv is executed as root.
if [[ ! -e $runtime ]]; then
    /usr/bin/python3 -I -m venv "$runtime"
fi
trusted_tree "$runtime" || { echo 'Runtime is writable by a non-root user; refusing.' >&2; exit 1; }
env -i PATH="$PATH" HOME=/root "$runtime/bin/python" -I -m pip install --disable-pip-version-check -r "$stage/requirements.lock"
trusted_tree "$runtime" || exit 1
# A readable, immutable candidate is tested without privileges or live secrets.
runuser -u journal -- env -i PATH="$PATH" HOME=/tmp "$runtime/bin/python" -I -c \
    'import sys,unittest; sys.path.insert(0,sys.argv[1]); suite=unittest.defaultTestLoader.discover(sys.argv[1]+"/qa"); result=unittest.TextTestRunner().run(suite); raise SystemExit(not result.wasSuccessful())' "$stage"

rollback_root=$(mktemp -d /var/backups/telegram-journal-code/release-XXXXXXXX)
install -m 600 "$controller" "$rollback_root/controller.py"
previous=$rollback_root/code
mkdir -p /etc/systemd/system/telegram-journal.service.d
if [[ -f /etc/systemd/system/telegram-journal.service.d/99-journal-runtime.conf ]]; then
    cp /etc/systemd/system/telegram-journal.service.d/99-journal-runtime.conf "$rollback_root/unit-before.conf"
fi
stopped=0
recover() {
    result=${1:-1}
    trap - ERR INT TERM
    if (( stopped )); then
        if [[ -f $previous/rollback.json ]]; then
            /usr/bin/python3 -I "$rollback_root/controller.py" rollback --app "$app" --previous "$previous" || {
                echo 'Code rollback failed. Service left stopped.' >&2; exit 1;
            }
        fi
        restore_unit
        systemctl start "$unit" || true
        echo 'Candidate rejected; previous service restart attempted.' >&2
    fi
    exit "$result"
}
trap 'recover $?' ERR
trap 'recover 130' INT
trap 'recover 143' TERM
# Capture systemd-selected secrets before stopping, then freeze application data.
# Backup runs under the protected runtime with isolated Python import semantics.
"$runtime/bin/python" -I "$stage/ops/backup_application.py" --app "$app" --service "$unit" --recipient "$recipient"
stopped=1
systemctl stop "$unit"
[[ $(systemctl show "$unit" -p MainPID --value) == 0 ]]
# Recheck after stop to close the race with a last accepted input event.
runuser -u journal -- /usr/bin/python3 -I "$stage/ops/check_inbox.py" "$app"
/usr/bin/python3 -I "$rollback_root/controller.py" install --source "$stage" --app "$app" --previous "$previous"
cat > /etc/systemd/system/telegram-journal.service.d/99-journal-runtime.conf <<EOF
[Service]
ExecStart=
ExecStart=$runtime/bin/python $app/bot_22_experimental.py
TimeoutStopSec=90
EOF
systemctl daemon-reload
since=$(date --iso-8601=seconds)
systemctl start "$unit"
ready=0
for (( attempt=0; attempt<90; attempt++ )); do
    if systemctl is-active --quiet "$unit" && journalctl -u "$unit" --since "$since" -o cat --no-pager | grep -F 'Журнал 2.4.2 RC. Бот запущен.' >/dev/null; then
        ready=1
        break
    fi
    sleep 1
done
(( ready ))
candidate_pid=$(systemctl show "$unit" -p MainPID --value)
for (( attempt=0; attempt<5; attempt++ )); do
    sleep 1
    systemctl is-active --quiet "$unit"
    [[ $(systemctl show "$unit" -p MainPID --value) == "$candidate_pid" ]]
done
/usr/bin/python3 -I "$rollback_root/controller.py" validate --source "$app"
trap - ERR INT TERM
echo '2.4.2 RC started; live QA is still required.'
echo "Code rollback directory: $previous"
