# Migration Report 2.5.7 RC

## Изменения схемы и данных

- 2.5.7 не содержит деструктивных изменений схемы. `ops/migrate_257.py` вызывает аддитивную идемпотентную сверку `ops/migrate_2561.py` → `ops/migrate_256.py` → проверку профилей: открытие профиля исходным кодом создаёт/поддерживает только аддитивные таблицы 2.5.6 (`jm_tombstones`, `jm_diagnostics`, `jm_clear_log`, `jm_feedback`, `jm_meta`), сверяет `memory_pending` и активные задачи.
- Сохраняются: существующие задачи (статусы/сроки/исполнители), архив (`ja_messages`/`ja_versions`/вложения), настройки/разрешения/Story/согласия, обратная связь (`jm_feedback`, зашифрованные payload'ы), поисковые индексы/очереди.
- Повторный запуск идемпотентен (в installer выполняется дважды: `migration` + `migration_idempotent`); прерывание не оставляет полуприменённых записей, т.к. операции аддитивные/SQLite transaction.
- Legacy-задачи «Дай бог» не удаляются автоматически: доступен только диагностический `cleanup_candidates` + контролируемый `apply_cleanup` с решением пользователя/владельца (массовая очистка — отдельная операция, не часть миграции).
- Rollback совместим: `ops/prepare_rollback_2511.py` допускает baseline `2.5.6.2 RC`, `ops/release_files.py rollback` возвращает код/конфигурацию, сохраняя текущие БД; `installed.json` не перезаписывается.

## Проверки

- Локальные/CI lifecycle: `qa/linux_release_257.py` в изолированном transient systemd unit (GitHub-hosted ubuntu-24.04) выполняет baseline 2.5.6.2 fixture (задача + архив + профиль + ключ), backup → restore/decrypt/integrity → install candidate → migration → migration_idempotent → probe (задача/архив не потеряны, нет дублей, SQLite integrity ok, uniform/tables present) → runtime/restart/crash recovery → rollback guard (UNKNOWN delivery refused) → rollback → baseline probe → reinstall → receipt в synthetic environment=test. Результат на точном SHA фиксируется в artifact `rc257-lifecycle`/`evidence.json`.
- Локально проверены `qa/test_deployment_256.py` (обновлён на 2.5.7, receipt/runtime/rollback baseline), `qa/ops` тесты (`qa/test_release_files.py`, `qa/test_deployment_events_248.py`, ...), synthetic backup/restore/rollback в полном регрессе.
- Ограничение: реальная production-миграция и backup/restore с production-ключами/root-правами не выполнялись (`NOT_VERIFIED` до разрешённой установки владельцем); установка создаёт и проверяет зашифрованный backup **до** остановки службы и автоматически откатывает код при критическом сбое.
