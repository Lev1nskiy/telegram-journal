#!/usr/bin/env bash
# Репетиция exact-SHA на существующем VPS. Обе службы стенда временные.
set -Eeuo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin SYSTEMD_PAGER=cat PAGER=cat GIT_PAGER=cat
umask 077
(( EUID == 0 ))
upload=${1:?Папка загрузки}
sha=${2:?SHA кандидата}
source_hash=${3:?SHA-256 source.zip}
baseline_hash=${4:?SHA-256 baseline.zip}
git_hash=${5:?SHA-256 Git-метаданных}
[[ $# == 5 && $sha =~ ^[0-9a-f]{40}$ ]]
for sum in "$source_hash" "$baseline_hash" "$git_hash"; do [[ $sum =~ ^[0-9a-f]{64}$ ]]; done
[[ ${SUDO_USER:-} =~ ^[a-z_][a-z_0-9-]*$ && $SUDO_USER != root ]]
[[ $upload == /home/"$SUDO_USER"/tj-qa-"${sha:0:12}" && $(readlink -f -- "$upload") == "$upload" ]]
unit=telegram-journal.service
root=/var/lib/telegram-journal-qa
python=/opt/journal-runtime-2.5.1.1/bin/python
models=/opt/journal-search-models/e5-small-int8
safe_dir() {
  [[ -d $1 && ! -L $1 ]]
  local uid mode
  read -r uid mode < <(stat -c '%u %a' -- "$1")
  [[ $uid == 0 ]] && (( (8#$mode & 8#022) == 0 ))
}
for dir in / /opt /opt/journal-runtime-2.5.1.1 /opt/journal-runtime-2.5.1.1/bin /opt/journal-search-models "$models" /var /var/lib; do safe_dir "$dir"; done
[[ $(stat -Lc %u "$python") == 0 && $(stat -fc %T /sys/fs/cgroup) == cgroup2fs ]]
sha256sum --version >/dev/null
command -v age age-keygen unzip git >/dev/null
read_production() {
  systemctl --no-pager is-active --quiet "$unit"
  systemctl --no-pager show "$unit" -p MainPID -p NRestarts
}
systemctl --no-pager is-active --quiet "$unit"
production_before=$(read_production)
available() { awk '/^MemAvailable:/ { print $2; exit }' /proc/meminfo; }
(( $(available) >= 1800 * 1024 ))
if [[ ! -e $root && ! -L $root ]]; then mkdir -m 700 -- "$root"; fi
safe_dir "$root"
[[ $(stat -c '%a' "$root") == 700 ]]
work=$(mktemp -d "$root/run-XXXXXXXX")
echo "QA_WORK=$work"
for file in source.zip baseline.zip qa-git.zip; do
  [[ -f $upload/$file && ! -L $upload/$file ]]
  install -m 600 -- "$upload/$file" "$work/$file"
done
printf '%s  %s\n' "$source_hash" "$work/source.zip" "$baseline_hash" "$work/baseline.zip" \
  "$git_hash" "$work/qa-git.zip" | sha256sum --strict -c -
unzip -p "$work/source.zip" qa/linux_release_252.py > "$work/rehearse.py"
mkdir -m 700 "$work/resources" "$work/assets" "$work/assets/model" "$work/assets/soak" "$work/assets/soak/model"
for file in model.onnx tokenizer.json; do
  [[ -f $models/$file && ! -L $models/$file ]]
  install -m 600 -- "$models/$file" "$work/assets/model/$file"
  ln -- "$work/assets/model/$file" "$work/assets/soak/model/$file"
done
id=$(tr -d - </proc/sys/kernel/random/uuid)
lifecycle=telegram-journal-qa-lifecycle-$id.service
resource=telegram-journal-qa-resources-$id.service
cpu_control=telegram-journal-qa-cpu-control-$id.service
sandbox=(--collect --wait --pipe --property=ProtectSystem=strict --property=ProtectHome=yes
  --property=PrivateTmp=yes --property=PrivateNetwork=yes --property=PrivateDevices=yes --property=ProtectProc=invisible
  --property=ProtectKernelTunables=yes --property=ProtectKernelModules=yes --property=ProtectControlGroups=yes
  --property=NoNewPrivileges=yes --property=CapabilityBoundingSet= --property=RestrictSUIDSGID=yes
  --property=RestrictAddressFamilies=AF_UNIX --property=MemorySwapMax=0 --property=KillMode=control-group
  --property="ReadWritePaths=$work"
  --property='InaccessiblePaths=-/opt/telegram-journal -/opt/telegram-journal-releases -/etc/telegram-journal -/etc/default/telegram-journal -/etc/systemd/system/telegram-journal.service -/etc/systemd/system/telegram-journal.service.d -/var/backups/telegram-journal -/var/backups/telegram-journal-code -/var/lib/telegram-journal-deployments -/run/systemd/private -/run/dbus/system_bus_socket -/run/user'
  --setenv="HOME=$work" --setenv="TMPDIR=$work" --setenv=SYSTEMD_PAGER=cat --setenv=PYTHONUTF8=1
  --setenv=OPENBLAS_NUM_THREADS=1 --setenv=TOKENIZERS_PARALLELISM=false)

deliver_reports() {
  local status=$? file result_directory
  trap - EXIT
  result_directory=$upload/results-$id
  if runuser -u "$SUDO_USER" -- mkdir -m 700 -- "$result_directory"; then
    for file in "$work"/*.log "$work"/*.json "$work/resources"/*.json; do
      if [[ -f $file && ! -L $file ]]; then
        runuser -u "$SUDO_USER" -- tee -- "$result_directory/${file##*/}" < "$file" >/dev/null || true
      fi
    done
    echo "QA_RESULTS=$result_directory"
  fi
  printf 'QA_EXIT=%s\n' "$status"
  exit "$status"
}
trap deliver_reports EXIT

systemd-run --unit="$lifecycle" "${sandbox[@]}" --working-directory="$work" \
  --property=CPUQuota=60% --property=MemoryMax=768M --property=CPUWeight=20 \
  --property=TasksMax=96 --property=RuntimeMaxSec=600 \
  "$python" -I "$work/rehearse.py" --work "$work" --commit "$sha" --archive-sha256 "$source_hash" \
  2>&1 | tee "$work/lifecycle-unit.log"
[[ $(read_production) == "$production_before" ]]

src=$work/candidate
unzip -q "$work/qa-git.zip" -d "$src"
[[ $(git --no-pager -C "$src" rev-parse HEAD) == "$sha" ]]
git --no-pager -C "$src" reset --mixed --quiet HEAD
git --no-pager -C "$src" diff --quiet HEAD --
(( $(available) >= 1800 * 1024 ))
systemd-run --unit="$cpu_control" "${sandbox[@]}" --working-directory="$src" \
  --property=CPUQuota=100% --property=MemoryMax=384M --property=CPUWeight=20 \
  --property=TasksMax=24 --property=RuntimeMaxSec=30 \
  "$python" "$src/qa/cgroup_probe_2511.py" "$work/resources/cpu-positive-control.json" --positive-control "$sha" \
  2>&1 | tee "$work/cpu-control-unit.log"
[[ $(read_production) == "$production_before" ]]
systemd-run --unit="$resource" "${sandbox[@]}" --working-directory="$src" \
  --property=CPUQuota=200% --property=MemoryMax=3800M --property=MemoryHigh=1700M \
  --property=CPUWeight=20 --property=TasksMax=128 --property=RuntimeMaxSec=3300 \
  "$python" "$src/qa/run_resource_profile_2511.py" --work "$work/assets" --output "$work/resources" \
  --cpu-control "$work/resources/cpu-positive-control.json" \
  > "$work/resource-unit.log" 2>&1 &
runner=$!
group=/sys/fs/cgroup/system.slice/$resource
guard_result=PASS
while kill -0 "$runner" 2>/dev/null; do
  usage=0
  if [[ -r $group/memory.current ]]; then read -r usage < "$group/memory.current" || usage=0; fi
  if (( $(available) < 768 * 1024 || usage > 1500 * 1024 * 1024 )) || [[ $(read_production) != "$production_before" ]]; then
    guard_result=STOPPED_FOR_PRODUCTION_SAFETY
    systemctl --no-pager stop "$resource" || true
    break
  fi
  sleep 1
done
resource_exit=0
wait "$runner" || resource_exit=$?
printf '%s\n' "$guard_result" > "$work/load-guard.log"
cat "$work/resource-unit.log"
[[ $(read_production) == "$production_before" && $guard_result == PASS && $resource_exit == 0 ]]
