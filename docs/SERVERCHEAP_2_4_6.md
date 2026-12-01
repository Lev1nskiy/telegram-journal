# ServerCheap update — 2.4.6 RC

No server commands in this document have been run against the production VPS by the developer. The installer supports the **exact published code manifests** of 2.4.5.1 (`ebf1f93da7a56225943f50095ae2adcd8c7065e4`) or 2.4.5.2 (`636a20cb88a427b392017191150339fd00016f6a`). A version banner alone is insufficient. Other versions or locally modified source fail closed; do not overwrite working source to force the check.

Prerequisites: Ubuntu 24.04, Python 3.12 + venv, age, existing service `telegram-journal.service`, application user `journal`, `/opt/telegram-journal/app`, original profile keys, existing public age backup recipient. Runtime is `/opt/journal-runtime-2.4.6`, owned and writable only by root. No app-owned venv executes as root. Existing token/key/environment/systemd secrets are not replaced. Memory and Voice need no separate user permit or enable step; existing technical provider/Free/ZDR/key gates remain.

## Prepare a reviewed immutable code snapshot

Choose the **exact 2.4.6 commit from the PR**, not a moving branch, and put it in `RELEASE_SHA` below. `AGE_RECIPIENT` is your existing **public** backup recipient, not the private identity. No new cloud account or billable fallback is enabled.

```bash
RELEASE_SHA='REPLACE_WITH_REVIEWED_FULL_2_4_6_SHA'
AGE_RECIPIENT='age1REPLACE_WITH_EXISTING_PUBLIC_RECIPIENT'
curl --fail --location "https://github.com/Lev1nskiy/telegram-journal/archive/${RELEASE_SHA}.tar.gz" -o /tmp/telegram-journal-246.tar.gz
sudo install -d -o root -g root -m 755 /opt/telegram-journal-releases/2.4.6
sudo tar --no-same-owner --strip-components=1 -xzf /tmp/telegram-journal-246.tar.gz -C /opt/telegram-journal-releases/2.4.6
sudo chown -R root:root /opt/telegram-journal-releases/2.4.6
sudo find /opt/telegram-journal-releases/2.4.6 -type d -exec chmod 755 {} +
sudo find /opt/telegram-journal-releases/2.4.6 -type f -exec chmod 644 {} +
sudo /usr/bin/python3 -I /opt/telegram-journal-releases/2.4.6/ops/release_files.py validate --source /opt/telegram-journal-releases/2.4.6
```

Use a fresh stage directory; do not mix previous staging files. Verify the downloaded commit against the published SHA before executing the reviewed code. A manifest authenticates internal consistency, not an arbitrary download's publisher.

## Update only when you decide to deploy

```bash
sudo /bin/bash /opt/telegram-journal-releases/2.4.6/ops/install_candidate.sh "$AGE_RECIPIENT"
sudo systemctl show telegram-journal -p ActiveState -p SubState -p MainPID -p NRestarts -p ExecStart -p Description
sudo journalctl -u telegram-journal -n 50 --no-pager
```

The installer verifies trusted stage/runtime ancestors, manifest/baseline/resources and a single-update lock. It installs the pinned lightweight runtime, runs tests as journal without live secrets, makes the existing age backup, stops the one polling service, verifies PID 0, saves code undo information, copies public code, migrates as journal, updates systemd runtime/Description, then checks version banner/stable PID/Health/manifest. Failure phases are printed and controlled rollback is attempted. It does not launch a second poller.

Keep the printed exact `Code rollback directory`. Verify in the bot `/version`, `/settings`, `/tasks`, `/reminders`; this is optional manual verification, not a release-blocking Live QA request. Telegram menu registration updates idempotently on start. Missing Groq configuration leaves the rest of Journal operational.

## Controlled code rollback

```bash
sudo /bin/bash /opt/telegram-journal-releases/2.4.6/ops/install_candidate.sh --rollback /var/backups/telegram-journal-code/release-EXACT_VALUE/code
sudo systemctl show telegram-journal -p ActiveState -p MainPID -p ExecStart -p Description
sudo journalctl -u telegram-journal -n 30 --no-pager
```

Use only the exact directory printed by this installation. The baseline manifest is checked before stopping. UI rollback preparation removes transient new UI callbacks and queued cards, and expires ranked search state. It preserves original profile keys, owners, archives, task IDs, reminders, current inbox/cursor/Voice quota/jobs and appearance preference. Old code ignores UI preferences/tables; upgrading again restores the preference. Original systemd runtime and description drop-ins are restored. If preparation or code integrity fails, the service stays stopped for inspection rather than claiming successful recovery.

This is a **code rollback**, not restoration of an old database snapshot over new events. For storage corruption use the existing age recovery procedure and original keys, after stopping the service. Real age restoration was tested only on disposable synthetic data in this release. Ubuntu/systemd/production datasets remain unverified here.
