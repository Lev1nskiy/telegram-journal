#!/usr/bin/env bash
set -Eeuo pipefail
export SYSTEMD_PAGER=cat
[[ ${GITHUB_ACTIONS:-} == true && ${RUNNER_ENVIRONMENT:-} == github-hosted ]]
sha=${1:?Требуется SHA кандидата}
reports=${2:?Требуется каталог результатов}
[[ $sha =~ ^[a-f0-9]{40}$ && $(git rev-parse HEAD) == "$sha" ]]
test ! -e /opt/telegram-journal
test ! -e /etc/telegram-journal
mode=--rehearsal-2571
mkdir -p "$reports"
sudo apt-get update -qq
sudo apt-get install -y -qq age python3-venv
sudo install -d -m 700 /var/lib/telegram-journal-qa
work_a=$(sudo mktemp -d /var/lib/telegram-journal-qa/run-XXXXXXXX)
work_b=$(sudo mktemp -d /var/lib/telegram-journal-qa/run-XXXXXXXX)
collect() {
  local status=$?
  trap - EXIT
  sudo find "$work_a" "$work_b" -maxdepth 1 -type f \( -name '*.log' -o -name 'linux-rehearsal-2571-*.json' -o -name 'lifecycle-metrics-2571.json' \) \
    -exec install -o "$(id -u)" -g "$(id -g)" -m 600 -t "$reports" -- {} + 2>/dev/null || true
  exit "$status"
}
trap collect EXIT
git archive --format=zip "$sha" | sudo tee "$work_a/source.zip" >/dev/null
sudo install -m 600 "$work_a/source.zip" "$work_b/source.zip"
source_hash=$(sudo sha256sum "$work_a/source.zip" | cut -d ' ' -f1)
sudo install -o "$(id -u)" -g "$(id -g)" -m 600 "$work_a/source.zip" "$reports/source.zip"
(cd "$reports"; printf '%s  source.zip\n' "$source_hash" > SHA256SUMS; sha256sum --strict -c SHA256SUMS)

run_one() {
  local work=$1 baseline_sha=$2 old_version=$3 label=$4
  local manifest_hash id
  git archive --format=zip "$baseline_sha" | sudo tee "$work/baseline.zip" >/dev/null
  git show "$baseline_sha:SHA256SUMS" > "$reports/baseline-$label.sha256"
  manifest_hash=$(sha256sum "$reports/baseline-$label.sha256" | cut -d ' ' -f1)
  printf '%s  SHA256SUMS\n' "$manifest_hash" >> "$reports/baseline-$label.sha256"
  sudo install -m 600 "$reports/baseline-$label.sha256" "$work/baseline.sha256"
  sudo install -m 600 qa/linux_release_2571.py "$work/rehearse.py"
  sudo /usr/bin/python3 -m venv "$work/venv"
  sudo "$work/venv/bin/python" -m pip install --disable-pip-version-check -r requirements.lock -r requirements-nlp.lock
  sudo install -d -m 755 "$work/models"
  sudo "$work/venv/bin/python" -I ops/search_model_assets.py --registry search_models.json --root "$work/models"
  id=$(tr -d - </proc/sys/kernel/random/uuid)
  sudo systemd-run --unit="telegram-journal-qa-lifecycle-$id.service" --collect --wait --pipe \
    --working-directory="$work" --property=ProtectSystem=strict --property=ProtectHome=yes \
    --property=PrivateTmp=yes --property=PrivateNetwork=yes --property=PrivateDevices=yes \
    --property=ProtectProc=invisible --property=NoNewPrivileges=yes --property=CapabilityBoundingSet= \
    --property=RestrictAddressFamilies=AF_UNIX --property=MemorySwapMax=0 --property=MemoryMax=768M \
    --property="ReadWritePaths=$work" --property=RuntimeMaxSec=900 \
    --property='InaccessiblePaths=-/run/systemd/private -/run/dbus/system_bus_socket -/run/user' \
    "$work/venv/bin/python" -I "$work/rehearse.py" --work "$work" --commit "$sha" \
    --archive-sha256 "$source_hash" --old-version "$old_version" --baseline-sha "$baseline_sha" \
    --report-name "linux-rehearsal-2571-$label.json" "$mode" \
    2>&1 | tee "$reports/lifecycle-unit-$label.log"
}
run_one "$work_a" 0774083d7dea492fcc6c256dae2855ca7dc066a4 "2.5.6.2 RC" "from-2562"
run_one "$work_b" a805021fcb98281419248769ed8a89caee4761cc "2.5.7 RC" "from-257"
