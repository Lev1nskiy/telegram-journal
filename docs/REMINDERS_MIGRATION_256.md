# Reminders Migration 2.5.6 RC

## 1. Характер миграции

Миграция Reminders 2.5.6 **аддитивная и идемпотентная**. Она выполняется при штатном открытии профиля (`JournalMemory.init_tasks()`):

- `CREATE TABLE IF NOT EXISTS jm_tombstones(...)`;
- `CREATE TABLE IF NOT EXISTS jm_diagnostics(...)`;
- `CREATE TABLE IF NOT EXISTS jm_clear_log(...)`;
- `CREATE TABLE IF NOT EXISTS jm_feedback(...)`;
- маркер `jm_meta(name='engine2', value=1)` вставляется через `INSERT OR IGNORE`.

Существующие таблицы задач (`jm_tasks`, `jm_sources`, `jm_parts`, `jm_delivery`), очередь, архив, Story Insights/Vault, согласия и настройки не переписываются и не удаляются. Старые задачи **не очищаются автоматически**; они остаются активными и получают вычисляемого исполнителя (`executor_of()` по старому `assignee`) без потери идентификаторов и сроков. Повторное открытие/повторный запуск `ops/migrate_256.py` не меняет данные.

`ops/migrate_256.py` (через `ops/migrate_2452.migrate`) проверяет owner, `PRAGMA integrity_check`, `foreign_key_check` и неизменность ключей профилей; архив не переигрывается.

## 2. Rollback

- Откат кода 2.5.6 → 2.5.5.2 RC возвращает код/systemd/`installed.json`, сохраняя новые базы и зашифрованные данные.
- Удалённые полной очисткой задачи остаются удалёнными: старый код читает ту же `jm_tasks`, а `memory_seen`-маркеры и tombstone-ключи не дают `LegacyMemory.observe` восстановить старую задачу из источника.
- Отменённые напоминания/очереди не восстанавливаются, потому что записи очереди удалены, а projection пуст.
- `ops/prepare_rollback_2511.py` дополнен допустимым baseline `2.5.5.2 RC`; UNKNOWN-доставки по-прежнему блокируют откат.
- Полное восстановление старого снимка VPS — отдельная операция с риском потери новых сообщений; обычный code rollback его не делает.

## 3. Проверка

`CLEAR-010` (перезапуск), `CLEAR-011` (правка старого источника), `CLEAR-027` (многосоставное сообщение), `CLEAR-028` (открытие/переоткрытие профиля без автоочистки и вызов `LegacyMemory.observe` после очистки) — PASS. Дополнительно существующие тесты `test_application_backup`, `verify_upgrade`, `verify_rollback`, `test_release_files` и полная portable-регрессия проходят.

Изолированная Linux-репетиция `qa/linux_release_256.py` / `qa/run_hosted_release_256.sh` на финальном SHA проходит: baseline `77b4933` → кандидат 2.5.6, проверка stage/manifest/pip, age backup/restore/decrypt, установка, `ops/migrate_256.py` и повторная идемпотентная миграция, runtime Health/Recovery, graceful restart, crash recovery, mock-нагрузка на 1353 строках, rollback guard/rollback/reinstall и целостность ключей; production при этом не изменяется. Артефакты — `reports/linux-rehearsal-256.json`, `reports/lifecycle-metrics-256.json`, `reports/ci-run.json` в комплекте `dist/2.5.6`.
