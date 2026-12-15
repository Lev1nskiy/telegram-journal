#!/usr/bin/env bash
set -Eeuo pipefail
export SYSTEMD_PAGER=cat
[[ ${GITHUB_ACTIONS:-} == true && ${RUNNER_ENVIRONMENT:-} == github-hosted ]]
sha=${1:?Требуется SHA кандидата}
reports=${2:?Требуется каталог результатов}
[[ $sha =~ ^[a-f0-9]{40}$ && $(git rev-parse HEAD) == "$sha" ]]
test ! -e /opt/telegram-journal
test ! -e /etc/telegram-journal
baseline=caf1f9ab6859fe0d9cbf0b2523a84d47a669118f
mode=--rehearsal-2521
if [[ ${3:-} == 255 ]]; then
  baseline=597e32397071356cf407a097a7d24a36da617b64
  mode=--rehearsal-255
elif [[ ${3:-} == 2551 ]]; then
  baseline=3266e29099a6873053cc36ed3e444fcc79c2ecc9
  mode=--rehearsal-2551
fi
mkdir -p "$reports"
sudo apt-get update -qq
sudo apt-get install -y -qq age python3-venv
sudo install -d -m 700 /var/lib/telegram-journal-qa
work=$(sudo mktemp -d /var/lib/telegram-journal-qa/run-XXXXXXXX)
collect() {
  local status=$?
  trap - EXIT
  sudo find "$work" -maxdepth 1 -type f \( -name '*.log' -o -name 'linux-rehearsal-252.json' \) \
    -exec install -o "$(id -u)" -g "$(id -g)" -m 600 -t "$reports" -- {} +
  exit "$status"
}
trap collect EXIT
git archive --format=zip "$sha" | sudo tee "$work/source.zip" >/dev/null
sudo install -o "$(id -u)" -g "$(id -g)" -m 600 "$work/source.zip" "$reports/source.zip"
git archive --format=zip "$baseline" | sudo tee "$work/baseline.zip" >/dev/null
git show "$baseline:SHA256SUMS" > "$reports/baseline.sha256"
manifest_hash=$(sha256sum "$reports/baseline.sha256" | cut -d ' ' -f1)
if [[ $mode == --rehearsal-255 ]]; then
  [[ $manifest_hash == 09ce215f683429c7c5279c09e6d05fd37c72fbe48f87a7890fed1423ee607aca ]]
elif [[ $mode == --rehearsal-2551 ]]; then
  [[ $manifest_hash == e18a8a67598ec30bd92a40215e22e0621e9b97d308d975323fa59792fcfc92c3 ]]
fi
printf '%s  SHA256SUMS\n' "$manifest_hash" >> "$reports/baseline.sha256"
sudo install -m 600 "$reports/baseline.sha256" "$work/baseline.sha256"
sudo install -m 600 qa/linux_release_255.py "$work/rehearse.py"
sudo /usr/bin/python3 -m venv "$work/venv"
sudo "$work/venv/bin/python" -m pip install --disable-pip-version-check -r requirements.lock
source_hash=$(sudo sha256sum "$work/source.zip" | cut -d ' ' -f1)
(cd "$reports"; printf '%s  source.zip\n' "$source_hash" > SHA256SUMS; sha256sum --strict -c SHA256SUMS)
sudo install -d -m 755 "$work/models"
sudo "$work/venv/bin/python" -I ops/search_model_assets.py --registry search_models.json --root "$work/models"
id=$(tr -d - </proc/sys/kernel/random/uuid)
sudo systemd-run --unit="telegram-journal-qa-lifecycle-$id.service" --collect --wait --pipe \
  --working-directory="$work" --property=ProtectSystem=strict --property=ProtectHome=yes \
  --property=PrivateTmp=yes --property=PrivateNetwork=yes --property=PrivateDevices=yes \
  --property=ProtectProc=invisible --property=NoNewPrivileges=yes --property=CapabilityBoundingSet= \
  --property=RestrictAddressFamilies=AF_UNIX --property=MemorySwapMax=0 --property=MemoryMax=768M \
  --property="ReadWritePaths=$work" --property=RuntimeMaxSec=600 \
  --property='InaccessiblePaths=-/run/systemd/private -/run/dbus/system_bus_socket -/run/user' \
  "$work/venv/bin/python" -I "$work/rehearse.py" --work "$work" --commit "$sha" --archive-sha256 "$source_hash" "$mode" \
  2>&1 | tee "$reports/lifecycle-unit.log"
