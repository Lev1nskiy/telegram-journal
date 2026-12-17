# Backup / Restore Report — 2.5.7.1 RC

- Порядок установщика: preflight → staging/kit verification → **создание и проверка зашифрованного age backup ДО остановки службы** → остановка службы → code install/migrate → health/recovery/smoke/stability. Обход порядка запрещён.
- Backup создаётся `ops/backup_application.py` с публичным recipient из `/etc/journal-backup.recipient`; `ops/deployment_receipt_2511.py --verify-backup` проверяет age-заголовок и `.sha256`; `installed.json` не перезаписывается.
- Восстановление проверено Linux lifecycle: age decrypt в изолированном каталоге, SHA-256 ключа профиля и SQLite integrity/readable profile; исходный ключ не меняется после install/rollback/reinstall.
- Rollback guard: `ops/prepare_rollback_2511.py` блокирует откат при `SENDING`/`UNKNOWN` доставках (`ROLLBACK_BLOCKED_UNKNOWN_DELIVERY`); после снятия синтетической неоднозначности откат проходит.
- Два пути (`2.5.6.2→2.5.7.1`, `2.5.7→2.5.7.1`) проверяются CI artifact `rc2571-lifecycle`; production backup/restore не выполнялись (NOT_DEPLOYED).
- Ограничение: реальные production backups/ключи не проверялись и не покидали VPS; после установки владельцем используются штатные backup/receipt механизмы.
