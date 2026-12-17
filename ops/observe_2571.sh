#!/bin/bash
# Telegram Journal 2.5.7.1 RC — read-only post-install observation helper.
# Samples service state, restarts, RAM/CPU, health, queues/DB sizes and log
# error markers.  It never stops/starts services, never writes to /opt or
# /var/lib/telegram-journal except the requested output JSONL file, and only
# marks observation complete after the requested wall-clock duration elapsed.
set -Eeuo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
unit=telegram-journal.service
app=/opt/telegram-journal/app
output=/home/journaladmin/observe-2571.jsonl
interval=300
duration=86400
while [[ $# -gt 0 ]]; do
  case "$1" in
    --unit) unit=${2:?}; shift 2 ;;
    --app) app=${2:?}; shift 2 ;;
    --output) output=${2:?}; shift 2 ;;
    --interval) interval=${2:?}; shift 2 ;;
    --duration) duration=${2:?}; shift 2 ;;
    *) echo "usage: $0 [--unit NAME] [--app DIR] [--output FILE] [--interval SEC] [--duration SEC]" >&2; exit 2 ;;
  esac
done
[[ $interval =~ ^[0-9]+$ && $duration =~ ^[0-9]+$ && $interval -gt 0 && $duration -gt 0 ]]
mkdir -p "$(dirname "$output")"
touch "$output"
chmod 600 "$output" 2>/dev/null || true
start_epoch=$(date +%s)
end_epoch=$((start_epoch + duration))

sample() {
  local now pid restarts active sub mem_kb rss_kb cpu_ticks clk health reasons load1 load2 load3
  now=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  active=$(systemctl is-active "$unit" 2>/dev/null || true)
  sub=$(systemctl show "$unit" -p SubState --value 2>/dev/null || true)
  restarts=$(systemctl show "$unit" -p NRestarts --value 2>/dev/null || echo -1)
  pid=$(systemctl show "$unit" -p MainPID --value 2>/dev/null || echo 0)
  mem_kb=0; rss_kb=0; cpu_ticks=0; clk=$(getconf CLK_TCK 2>/dev/null || echo 100)
  if [[ $pid =~ ^[0-9]+$ && $pid -gt 0 && -r /proc/$pid/status ]]; then
    mem_kb=$(awk '/VmRSS:/{print $2; exit}' /proc/$pid/status 2>/dev/null || echo 0)
    cpu_ticks=$(awk '{print $14+$15}' /proc/$pid/stat 2>/dev/null || echo 0)
  fi
  health='{}'
  if [[ -r $app/.journal-health.json ]]; then
    health=$(/usr/bin/python3 -I - "$app/.journal-health.json" <<'PY'
import json, sys
try:
    d = json.load(open(sys.argv[1], encoding='utf-8'))
    keys = ('state', 'readiness', 'version', 'reasons', 'inbox', 'heartbeat', 'external_api_stale')
    print(json.dumps({k: d.get(k) for k in keys if k in d}, ensure_ascii=False, separators=(',', ':')))
except Exception:
    print('{}')
PY
)
  fi
  local log_lines=0 log_errors=0 db_bytes=0 wal_bytes=0
  if command -v journalctl >/dev/null 2>&1; then
    log_lines=$(journalctl -u "$unit" --since "@$(( $(date +%s) - 2*interval ))" --no-pager 2>/dev/null | wc -l || echo 0)
    log_errors=$(journalctl -u "$unit" --since "@$(( $(date +%s) - 2*interval ))" --no-pager -p 3 2>/dev/null | wc -l || echo 0)
  fi
  for db in "$app"/journal-*.sqlite3 "$app"/accounts-*/journal-*.sqlite3; do
    [[ -f $db ]] || continue
    db_bytes=$((db_bytes + $(stat -c %s "$db" 2>/dev/null || echo 0)))
    [[ -f $db-wal ]] && wal_bytes=$((wal_bytes + $(stat -c %s "$db-wal" 2>/dev/null || echo 0)))
  done
  local malformed=0
  if grep -Eq 'Traceback|CRITICAL|FATAL|database is locked|disk I/O error' <<<"$health"; then malformed=1; fi
  printf '{"timestamp":"%s","epoch":%s,"active":"%s","substate":"%s","nrestarts":%s,"main_pid":%s,"rss_kb":%s,"cpu_ticks":%s,"clk_tck":%s,"health":%s,"log_lines_recent":%s,"log_errors_recent":%s,"db_bytes":%s,"wal_bytes":%s,"malformed_health":%s}\n' \
    "$now" "$(date +%s)" "$active" "$sub" "$restarts" "$pid" "$mem_kb" "$cpu_ticks" "$clk" "$health" "$log_lines" "$log_errors" "$db_bytes" "$wal_bytes" "$malformed" >> "$output"
  echo "$now active=$active substate=$sub restarts=$restarts rss_kb=$mem_kb db_bytes=$db_bytes wal_bytes=$wal_bytes health=$health"
}

while true; do
  sample
  now_epoch=$(date +%s)
  if (( now_epoch >= end_epoch )); then
    printf '{"event":"OBSERVATION_COMPLETE","epoch":%s,"elapsed_seconds":%s,"requested_duration":%s}\n' \
      "$now_epoch" "$((now_epoch - start_epoch))" "$duration" >> "$output"
    echo "OBSERVATION_COMPLETE elapsed_seconds=$((now_epoch - start_epoch)) requested=$duration"
    break
  fi
  sleep "$interval"
done
