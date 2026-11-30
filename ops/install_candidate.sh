#!/usr/bin/env bash
# Run this staged copy as root. It never launches a second polling process.
set -Eeuo pipefail
umask 077

app=/opt/telegram-journal/app
unit=telegram-journal.service
stage=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
version=$(python3 - "$stage/bot_22_experimental.py" <<'PY'
import ast, pathlib, sys
tree = ast.parse(pathlib.Path(sys.argv[1]).read_text())
for node in tree.body:
    if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'VERSION' for t in node.targets):
        value = ast.literal_eval(node.value)
        if not isinstance(value, str):
            raise SystemExit('Invalid release version')
        print(value)
        break
else:
    raise SystemExit('Missing release version')
PY
)

if (( EUID != 0 )); then
    echo 'Run with sudo.' >&2
    exit 1
fi
mkdir -p -m 700 /var/backups/telegram-journal-code
exec 9>/var/backups/telegram-journal-code/update.lock
flock -n 9 || { echo 'Another release operation is running.' >&2; exit 1; }

if [[ ${1:-} == --rollback ]]; then
    previous=${2:?Supply the previous-code directory printed by the installer}
    [[ $previous == /var/backups/telegram-journal-code/*/code && -f $previous/rollback.json ]]
    systemctl stop "$unit"
    # Code rollback retains the current database, tokens and encryption keys.
    python3 "$stage/ops/release_files.py" rollback --app "$app" --previous "$previous"
    systemctl start "$unit"
    echo 'Previous code restored; current application data retained.'
    exit
fi

recipient=${1:?Supply the public age1... backup recipient}
[[ $recipient == age1* ]]
[[ $(systemctl show "$unit" -p WorkingDirectory --value) == "$app" ]]
[[ $(systemctl show "$unit" -p User --value) == journal ]]
systemctl is-active --quiet "$unit"
pid=$(systemctl show "$unit" -p MainPID --value)

# Read only the command needed to locate the existing virtual environment.
runtime=$(python3 - "$pid" "$app" <<'PY'
import pathlib, sys
parts = (pathlib.Path('/proc') / sys.argv[1] / 'cmdline').read_bytes().split(b'\0')
runtime = pathlib.Path(parts[0].decode())
if not runtime.is_absolute() or not runtime.name.startswith('python') or not runtime.is_file():
    raise SystemExit('Cannot identify the existing service Python safely')
entry = pathlib.Path(sys.argv[2]) / 'bot_22_experimental.py'
if not any(pathlib.Path(p.decode()).name == entry.name for p in parts[1:] if p):
    raise SystemExit('Unexpected service entry point')
print(runtime)
PY
)

python3 "$stage/ops/release_files.py" validate --source "$stage"
python3 - "$app" <<'PY'
import hashlib, pathlib, sys
root = pathlib.Path(sys.argv[1])
expected = {
    ('ca0b8752408308036671de582bc802b585cd24f189392496a0d1c786b9b37627',
     '734611bcb1b244b66c62d15d5297fbabde5b5d5b582d48c7597c307eaf75ac06'),
    ('aa432acbda82b09005d548847787e2076880c3316cc189100410d987efb4f5c3',
     'a8214112c9756097b80739d8b1a7b6cf38de18e56e98dd5289513ee7e1e86eda'),
}
actual = tuple(hashlib.sha256((root / name).read_bytes()).hexdigest()
               for name in ('bot_22_experimental.py', 'dialog_archive.py'))
if actual not in expected:
    raise SystemExit('Installed files differ from supported 2.2.3 or 2.3.4 baselines; no update applied')
PY

# Tests use temporary databases and a mocked transport; the live bot keeps running.
( cd "$stage"; "$runtime" -m unittest discover -s qa -q )
"$runtime" "$stage/ops/backup_application.py" --app "$app" --service "$unit" --recipient "$recipient"

rollback_root=$(mktemp -d /var/backups/telegram-journal-code/release-XXXXXXXX)
cp "$stage/ops/release_files.py" "$rollback_root/controller.py"
previous=$rollback_root/code
stopped=0
recover() {
    result=${1:-1}
    trap - ERR INT TERM
    if (( stopped )); then
        if [[ -f $previous/rollback.json ]]; then
            if ! python3 "$rollback_root/controller.py" rollback --app "$app" --previous "$previous"; then
                echo 'Code restoration failed; service remains stopped to avoid mixed code.' >&2
                exit 1
            fi
        fi
        systemctl start "$unit" || true
        echo 'Candidate rejected; attempted to restart the previous installation.' >&2
    fi
    exit "$result"
}
trap 'recover $?' ERR
trap 'recover 130' INT
trap 'recover 143' TERM
stopped=1
systemctl stop "$unit"
[[ $(systemctl show "$unit" -p MainPID --value) == 0 ]]

# Old queued notifications can lack a consent attribution. Do not drop or send
# them under a new policy: abort the update and preserve the old installation.
python3 - "$app" <<'PY'
import contextlib, pathlib, sqlite3, sys
paths = list(pathlib.Path(sys.argv[1]).glob('journal-*.sqlite3'))
if len(paths) != 1:
    raise SystemExit('Expected one application database')
with contextlib.closing(sqlite3.connect(paths[0].resolve().as_uri() + '?mode=ro', uri=True)) as db:
    if db.execute('SELECT count(*) FROM queue').fetchone()[0]:
        raise SystemExit('Pending notifications remain; no update applied')
PY

python3 "$rollback_root/controller.py" install --source "$stage" --app "$app" --previous "$previous"
since=$(date --iso-8601=seconds)
systemctl start "$unit"
ready=0
for (( attempt=0; attempt<90; attempt++ )); do
    if systemctl is-active --quiet "$unit" && journalctl -u "$unit" --since "$since" -o cat --no-pager |
        python3 -c 'import sys; raise SystemExit(0 if "Журнал " + sys.argv[1] + ". Бот запущен." in sys.stdin.read() else 1)' "$version"; then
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
python3 "$rollback_root/controller.py" validate --source "$app"
trap - ERR INT TERM
echo "$version started. Telegram delivery and view-once retrieval still require a live test."
echo "Code rollback directory: $previous"
