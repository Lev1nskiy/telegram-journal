# Rollback Report 2.5.7 RC

## Механизм

- Код-rollback сохраняет текущие базы: `ops/release_files.py rollback` восстанавливает файлы предыдущего кода из `RC257_ROLLBACK_DIR/code` (baseline 2.5.6.2 RC, manifest SHA-256 `8e1f4ce1dd491f1119e8f535c003784e36ec66f796f8ea89b297af218312e210`), не откатывая новые сообщения/задачи/архив.
- `ops/install_257.sh` при любом критическом сбое после начала изменений (`ERR/INT/TERM`) останавливает службу, проверяет `SENDING/UNKNOWN` доставки через `ops/prepare_rollback_2511.py --previous-version '2.5.6.2 RC'`, возвращает код, проверяет manifest baseline, восстанавливает drop-in `zzz-2.5.7.conf`, проверяет Health/Recovery и печатает `RC257_ROLLED_BACK`; `installed.json` не перезаписывается (при внешнем изменении восстанавливается сохранённая копия).
- Плановый rollback: `sudo /bin/bash /opt/telegram-journal-releases/2.5.7/ops/install_257.sh rollback <RC257_ROLLBACK_DIR>`; перед плановым откатом владелец отзывает сеансы Story Insights в Telegram (при аварии — через «Устройства»).
- Неоднозначные доставки (`jr_sends`/`jr_control` state SENDING/UNKNOWN) блокируют rollback: `ROLLBACK_BLOCKED_UNKNOWN_DELIVERY` (проверено в lifecycle `ambiguous_delivery_refused`).

## Проверка

- `qa/linux_release_257.py` (CI job `lifecycle`): `rollback_guard`, `ambiguous_delivery_refused`, `rollback`, `rollback_validate`, `rollback_bytes`, `rollback_fixture`, `rollback_runtime`, `reinstall`, `reinstall_validate`, `reinstall_migration`, `reinstall_fixture`, `reinstall_runtime` — PASS на точном SHA (artifact `rc257-lifecycle`/`evidence.json`).
- Windows portable regression: `qa/test_release_files.py` (tampered candidate rejection, corrupt undo source, partial install rollback, private paths/symlinks), `qa/test_deployment_256.py` (rollback baseline accepts 2.5.6.2/2.5.7), `qa/test_deployment_events_248.py`.
- Реальный production rollback не выполнялся; production не изменялся. При установке владельцем автоматический rollback готов и не требует ручных промежуточных команд.
