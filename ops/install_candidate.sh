#!/usr/bin/env bash
# Execute only the reviewed root-owned release copy; never trust journal's runtime.
set -Eeuo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
unset PYTHONPATH PYTHONHOME BASH_ENV ENV CDPATH
umask 077
phase=preflight; printf 'JOURNAL_PHASE:%s\n' "$phase"
trap 'result=$?; echo "Installer failed: phase=$phase line=$LINENO exit=$result" >&2; exit "$result"' ERR
(( EUID == 0 )) || { echo 'Run the protected copy with sudo.' >&2; exit 1; }
app=/opt/telegram-journal/app
unit=telegram-journal.service
stage=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
runtime=/opt/journal-runtime-2.5.2
version='2.5.2 RC'
baseline_manifest=ops/baseline_2_5_1_1.sha256
baseline_sha=d657f9832db406037db7f5b0130f4a9e967584d2
baseline_version='2.5.1.1 RC'
controller=$stage/ops/release_files.py

# Fail before invoking ANY release Python or application interpreter. Check all
# ancestors as well as the tree, including symlink destinations in a venv.
trusted_path() {
    local path owner mode
    path=$(readlink -f -- "$1")
    while :; do
        owner=$(stat -c %u -- "$path") || return 1
        mode=$(stat -c %a -- "$path") || return 1
        if [[ $owner != 0 ]] || (( (8#$mode & 8#022) != 0 )); then
            echo "Untrusted release path: $path (uid=$owner mode=$mode)." >&2
            return 1
        fi
        [[ $path == / ]] && break
        path=$(dirname -- "$path")
    done
}
trusted_tree() {
    local unsafe
    trusted_path "$1" || return 1
    unsafe=$(find "$1" \( ! -user root -o \( ! -type l -a -perm /022 \) \) -print -quit) || return 1
    if [[ -n $unsafe ]]; then
        echo "Untrusted release tree entry: $unsafe ($(stat -c 'uid=%u mode=%a' -- "$unsafe"))." >&2
        return 1
    fi
    while IFS= read -r -d '' link; do trusted_path "$link" || return 1; done < <(find "$1" -type l -print0)
}
trusted_tree "$stage" || { echo 'Release and every parent must be root-owned and not group/world writable. Use /opt/telegram-journal-releases/2.5.3.' >&2; exit 1; }
trusted_path /usr/bin/python3 || exit 1
if grep -Fxq 'VERSION = "2.5.3 RC"' "$stage/bot_22_experimental.py"; then
    version='2.5.3 RC'
    runtime=/opt/journal-runtime-2.5.3
    baseline_manifest=ops/baseline_2_5_2.sha256
    baseline_sha=caf1f9ab6859fe0d9cbf0b2523a84d47a669118f
    baseline_version='2.5.2 RC'
    [[ $stage == /opt/telegram-journal-releases/2.5.3 ]]
    [[ ${1:-} == --rollback || ${3:-} == --local-evidence ]]
fi
if [[ ${3:-} == --local-evidence ]]; then
    [[ $# == 4 && ${2:-} =~ ^[0-9a-f]{40}$ ]]
    local_verifier=/usr/local/lib/telegram-journal/verify_local_release.py
    trusted_path "$local_verifier"
    /usr/bin/python3 -I "$local_verifier" --stage "$stage" --commit "$2" --archive "$4/source.zip" --evidence "$4/evidence.json" --reports "$4/reports"
fi
if [[ ${JOURNAL_INSTALL_CHILD:-0} != 1 ]]; then
    exec /usr/bin/python3 -I "$stage/ops/deployment_runner.py" "$@"
fi
verify_baseline() {
    local target=$1
    if ( cd "$target"; /usr/bin/sha256sum --strict --quiet -c "$stage/$baseline_manifest" ) >/dev/null 2>&1; then
        previous_version=$baseline_version
        echo "Verified baseline $baseline_sha"
        return 0
    fi
    echo "Требуется точный опубликованный baseline $baseline_version. Обновление остановлено." >&2
    return 1
}
mkdir -p -m 700 /var/backups/telegram-journal-code
trusted_path /var/backups/telegram-journal-code || { echo "Backup parent is not trusted." >&2; exit 1; }
# Old backup children are never executed or rewritten. Only the selected undo set is trusted.
[[ ! -L /var/backups/telegram-journal-code/update.lock ]]
if [[ -e /var/backups/telegram-journal-code/update.lock ]]; then
    [[ -f /var/backups/telegram-journal-code/update.lock ]]
    trusted_path /var/backups/telegram-journal-code/update.lock
fi
exec 9>/var/backups/telegram-journal-code/update.lock
flock -n 9 || { echo 'Another update is running.' >&2; exit 1; }

restore_unit() {
    if [[ -f $previous/../unit-before.conf ]]; then
        install -m 644 "$previous/../unit-before.conf" /etc/systemd/system/telegram-journal.service.d/99-journal-runtime.conf
    else
        rm -f /etc/systemd/system/telegram-journal.service.d/99-journal-runtime.conf
    fi
    if [[ -f $previous/../description-before.conf ]]; then
        install -m 644 "$previous/../description-before.conf" /etc/systemd/system/telegram-journal.service.d/zz-journal-description.conf
    else
        rm -f /etc/systemd/system/telegram-journal.service.d/zz-journal-description.conf
    fi
    systemctl daemon-reload
}
if [[ ${1:-} == --rollback ]]; then
    phase=rollback-preflight
    previous=${2:?Supply the exact code rollback directory}
    [[ $previous == /var/backups/telegram-journal-code/*/code && -f $previous/rollback.json ]]
    trusted_tree "$(dirname -- "$previous")" || exit 1
    # The exact 2.5.1.1 baseline shares the durable inbox protocol.
    verify_baseline "$previous"
    trusted_tree "$runtime" || exit 1
    systemctl stop "$unit"
    [[ $(systemctl show "$unit" -p MainPID --value) == 0 ]]
    runuser -u journal -- "$runtime/bin/python" -I "$stage/ops/prepare_rollback_2511.py" --app "$app" --previous-version "$previous_version"
    /usr/bin/python3 -I "$previous/../controller.py" rollback --app "$app" --previous "$previous"
    restore_unit
    systemctl start "$unit"
    echo 'Previous code and runtime selection restored. Current databases and keys retained.'
    exit
fi
phase=validate; printf 'JOURNAL_PHASE:%s\n' "$phase"
recipient=${1:?Supply a public age1... backup recipient}
[[ $recipient == age1* ]]
release_commit=${2:?Supply the exact reviewed release commit SHA}
[[ $release_commit =~ ^[0-9a-f]{40}$ ]]
[[ $(systemctl show "$unit" -p WorkingDirectory --value) == "$app" ]]
[[ $(systemctl show "$unit" -p User --value) == journal ]]
# Аварийное обновление допускает остановленный/нездоровый старый процесс.
# Code baseline, конфигурация, оригинальные ключи и backup всё равно обязательны.
command -v age >/dev/null
/usr/bin/python3 -I "$controller" validate --source "$stage"
# Compare every file in one authentic published baseline, including its manifest.
verify_baseline "$app"

# A fresh protected runtime is used for root backup helpers and the journal
# service alike. No code from /opt/telegram-journal/.venv is executed as root.
phase=resources; printf 'JOURNAL_PHASE:%s\n' "$phase"
/usr/bin/python3 -I "$stage/ops/preflight_2451.py" --app "$app" --stage "$stage" --backup /var/backups/telegram-journal-code
phase=runtime; printf 'JOURNAL_PHASE:%s\n' "$phase"
trusted_path /opt
if [[ ! -e $runtime ]]; then
    ( umask 022; /usr/bin/python3 -I -m venv "$runtime" )
fi
trusted_tree "$runtime" || { echo 'Runtime is writable by a non-root user; refusing.' >&2; exit 1; }
( umask 022; env -i PATH="$PATH" HOME=/root "$runtime/bin/python" -I -m pip install --disable-pip-version-check -r "$stage/requirements.lock" )
# Read/traverse for journal, write only for root, including a previously private runtime.
find "$runtime" -type d -exec chmod 755 {} +
find "$runtime" -type f ! -perm /111 -exec chmod 644 {} +
find "$runtime" -type f -perm /111 -exec chmod 755 {} +
trusted_tree "$runtime" || exit 1
phase=search-model; printf 'JOURNAL_PHASE:%s\n' "$phase"
"$runtime/bin/python" -I "$stage/ops/search_model_assets.py" --registry "$stage/search_models.json"
runuser -u journal -- "$runtime/bin/python" -I "$stage/ops/check_search_model.py"
phase=tests; printf 'JOURNAL_PHASE:%s\n' "$phase"
# A readable, immutable candidate is tested without privileges or live secrets.
deployment_mode=FULL_LOCAL
if [[ ${3:-} == --local-evidence ]]; then
    [[ $# == 4 ]]
    local_verifier=/usr/local/lib/telegram-journal/verify_local_release.py
    trusted_path "$local_verifier"
    /usr/bin/python3 -I "$local_verifier" --stage "$stage" --commit "$release_commit" --archive "$4/source.zip" --evidence "$4/evidence.json" --reports "$4/reports"
    deployment_mode=LOCAL_VERIFIED
elif [[ ${3:-} == --ci-evidence ]]; then
    [[ $# == 4 ]]
    # Никакое значение окружения не разрешает пропуск полного набора.
    /usr/bin/python3 -I "$stage/ops/ci_evidence.py" --evidence "$4" --stage "$stage" --commit "$release_commit"
    deployment_mode=VERIFIED_FAST
else
    [[ $# == 2 ]]
    /usr/bin/python3 -I "$stage/ops/ci_evidence.py" --cache-only --stage "$stage" --commit "$release_commit"
fi
printf 'JOURNAL_MODE:%s\n' "$deployment_mode"
if [[ $deployment_mode == VERIFIED_FAST || $deployment_mode == LOCAL_VERIFIED ]]; then
    runuser -u journal -- env -i PATH="$PATH" HOME=/tmp "$runtime/bin/python" -I "$stage/ops/deployment_smoke.py"
else
    runuser -u journal -- env -i PATH="$PATH" HOME=/tmp "$runtime/bin/python" -I "$stage/ops/deployment_checks.py"
fi

rollback_root=$(mktemp -d /var/backups/telegram-journal-code/release-XXXXXXXX)
install -m 600 "$controller" "$rollback_root/controller.py"
previous=$rollback_root/code
mkdir -p /etc/systemd/system/telegram-journal.service.d
if [[ -f /etc/systemd/system/telegram-journal.service.d/99-journal-runtime.conf ]]; then
    cp /etc/systemd/system/telegram-journal.service.d/99-journal-runtime.conf "$rollback_root/unit-before.conf"
fi
if [[ -f /etc/systemd/system/telegram-journal.service.d/zz-journal-description.conf ]]; then
    cp /etc/systemd/system/telegram-journal.service.d/zz-journal-description.conf "$rollback_root/description-before.conf"
fi
stopped=0
recover() {
    result=${1:-1}
    echo "Installer failed: phase=$phase exit=$result. Check this phase and the preceding output." >&2
    trap - ERR INT TERM
    if (( stopped )) && [[ $phase == recovery ]]; then
        systemctl stop "$unit" || true
        echo 'RECOVERY_GATE_FAILED: candidate code retained; service stopped; inspect structured recovery report. No automatic return to known-broken runtime.' >&2
        exit "$result"
    fi
    if (( stopped )); then
        systemctl stop "$unit" || { echo 'Cannot stop candidate. Code rollback refused.' >&2; exit 1; }
        [[ $(systemctl show "$unit" -p MainPID --value) == 0 ]] || exit 1
        rollback_prepared=1
        runuser -u journal -- "$runtime/bin/python" -I "$stage/ops/prepare_rollback_2511.py" --app "$app" --previous-version "$previous_version" || rollback_prepared=0
        if (( ! rollback_prepared )); then
            echo 'Rollback safety guard refused: candidate code/runtime retained; service left stopped for operator review.' >&2
            exit "$result"
        fi
        if [[ -f $previous/rollback.json ]]; then
            /usr/bin/python3 -I "$rollback_root/controller.py" rollback --app "$app" --previous "$previous" || {
                echo 'Code rollback failed. Service left stopped.' >&2; exit 1;
            }
        fi
        restore_unit
        if (( rollback_prepared )); then
            systemctl start "$unit" || true
            echo 'Candidate rejected; previous service restart attempted.' >&2
        else
            echo 'Code restored; service left stopped because rollback preparation failed.' >&2
        fi
    fi
    exit "$result"
}
trap 'recover $?' ERR
trap 'recover 130' INT
trap 'recover 143' TERM
# Capture systemd-selected secrets before stopping, then freeze application data.
# Backup runs under the protected runtime with isolated Python import semantics.
phase=backup; printf 'JOURNAL_PHASE:%s\n' "$phase"
backup_output=$("$runtime/bin/python" -I "$stage/ops/backup_application.py" --app "$app" --service "$unit" --recipient "$recipient")
printf '%s\n' "$backup_output"
backup_file=$(printf '%s\n' "$backup_output" | /usr/bin/grep -E '^/var/backups/telegram-journal/application-[^/]+\.tar\.gz\.age$')
[[ -f $backup_file && ! -L $backup_file ]]
"$runtime/bin/python" -I "$stage/ops/deployment_receipt_2511.py" --verify-backup "$backup_file"
printf 'JOURNAL_BACKUP_VERIFIED:%s\n' "$backup_file"
phase=stop; printf 'JOURNAL_PHASE:%s\n' "$phase"
stopped=1
systemctl stop "$unit"
[[ $(systemctl show "$unit" -p MainPID --value) == 0 ]]
# Durable inbox format is unchanged from 2.4.5. Do not discard or require an empty queue.
phase=resources; printf 'JOURNAL_PHASE:%s\n' "$phase"
/usr/bin/python3 -I "$stage/ops/preflight_2451.py" --app "$app" --stage "$stage" --backup /var/backups/telegram-journal
phase=install; printf 'JOURNAL_PHASE:%s\n' "$phase"
/usr/bin/python3 -I "$rollback_root/controller.py" install --source "$stage" --app "$app" --previous "$previous"
phase=migration; printf 'JOURNAL_PHASE:%s\n' "$phase"
runuser -u journal -- "$runtime/bin/python" -I "$stage/ops/migrate_251.py" --app "$app"
phase=systemd; printf 'JOURNAL_PHASE:%s\n' "$phase"
cat > /etc/systemd/system/telegram-journal.service.d/99-journal-runtime.conf <<EOF
[Service]
ExecStart=
ExecStart=$runtime/bin/python $app/bot_22_experimental.py
TimeoutStopSec=30
EOF
cat > /etc/systemd/system/telegram-journal.service.d/zz-journal-description.conf <<EOF
[Unit]
Description=Telegram Journal $version
EOF
systemctl daemon-reload
# Fail if a lexicographically later drop-in overrides the runtime we just selected.
selected=$(systemctl show "$unit" -p ExecStart --value)
[[ $selected == *"path=$runtime/bin/python ;"* ]]
[[ $selected == *"$app/bot_22_experimental.py"* ]]
[[ $(systemctl show "$unit" -p Description --value) == "Telegram Journal $version" ]]
phase=start; printf 'JOURNAL_PHASE:%s\n' "$phase"
since=$(date --iso-8601=seconds)
systemctl start "$unit"
ready=0
for (( attempt=0; attempt<90; attempt++ )); do
    if systemctl is-active --quiet "$unit" && journalctl -u "$unit" --since "$since" -o cat --no-pager | grep -F "Журнал $version. Бот запущен." >/dev/null; then
        ready=1
        break
    fi
    sleep 1
done
(( ready )) || { echo "Version banner missing after 90 seconds; inspect journalctl -u $unit." >&2; false; }
candidate_pid=$(systemctl show "$unit" -p MainPID --value)
for (( attempt=0; attempt<5; attempt++ )); do
    sleep 1
    systemctl is-active --quiet "$unit"
    [[ $(systemctl show "$unit" -p MainPID --value) == "$candidate_pid" ]]
done
phase=recovery; printf 'JOURNAL_PHASE:%s\n' "$phase"
/usr/bin/python3 -I "$stage/ops/recovery_gate_2503.py" --app "$app" --unit "$unit" --output "$rollback_root/recovery.json"
/usr/bin/python3 -I "$rollback_root/controller.py" validate --source "$app"
trap - ERR INT TERM
# All deployment gates have passed. Event publication is the final fallible action;
# a failed receipt leaves the healthy candidate installed but sends no announcement.
phase=deployment-event; printf 'JOURNAL_PHASE:%s\n' "$phase"
if ! /usr/bin/python3 -I -c 'import json,sys;sys.exit(json.load(open(sys.argv[1])).get("state")!="HEALTHY")' "$rollback_root/recovery.json"; then
    echo "AVAILABLE_DEGRADED: service kept running; no receipt/announcement. Inspect $rollback_root/recovery.json and follow docs/DEPLOYMENT_2_5_2.md."
    exit 0
fi
announcement=(--no-announcement)
# Автоматическое объявление запрещено для 2.5.2 RC.
"$runtime/bin/python" -I "$stage/ops/deployment_receipt_2511.py" --app "$app" --backup "$backup_file" --commit "$release_commit" --previous-version "$previous_version" --environment "${JOURNAL_DEPLOYMENT_ENVIRONMENT:-production}" "${announcement[@]}"
echo "$version запущен."
echo "Code rollback directory: $previous"
