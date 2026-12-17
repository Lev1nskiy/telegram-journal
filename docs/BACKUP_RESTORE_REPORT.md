# Backup / Restore Report 2.5.7 RC

## Механизмы

- Установщик `ops/install_257.sh` до остановки `telegram-journal.service` вызывает `ops/backup_application.py --app ... --service ... --recipient "$recipient"` (recipient читается из `/etc/journal-backup.recipient`, проверяется формат `age1...`), затем `ops/deployment_receipt_2511.py --verify-backup "$backup"`: проверяются age-заголовок `age-encryption.org/v1`, SHA-256 sidecar, права/владелец root, имя `application-*.tar.gz.age`.
- Восстановление проверяется в изолированном lifecycle: age decrypt синтетическим ключом, извлечение `app/journal-99.sqlite3` и `keys/99.key`, проверка `verify_key`/`PRAGMA integrity_check`, ключ профиля не изменяется; backup baseline 2.5.6.2 создаётся до установки 2.5.7 и проверяется.
- Шифрование/формат/пути не ослаблены; секреты и ключи не выводятся в отчёт; production backup-файлы и ключи не покидали VPS.

## Проверка

- Linux CI job `lifecycle` (artifact `rc257-lifecycle`): `baseline_bytes`, `backup`, `backup_verification`, `restored_profile`, `synthetic_recipient`, `recipient_public_key`, `deployment_smoke`, `migration`, `rollback_bytes` и др. — PASS на точном SHA (см. `evidence.json`).
- Локальные тесты backup/restore/receipt входят в Windows portable regression: `qa/test_deployment_256.py`, `qa/test_conversation`? (полный список — outcomes в `FULL_QA_REPORT.md`), а также тесты `ops/backup_application` не входят в Windows excluded только по POSIX-причинам и проверяются Linux CI.
- Реальный backup production и тест восстановления на production не выполнялись (`NOT_VERIFIED`), так как production не изменялся; после разрешённой установки backup создаётся автоматически и его путь/хеш попадают в `result.json`/`RC257_BACKUP`.
