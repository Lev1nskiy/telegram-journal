# Откат 2.4.5.2 → authentic 2.4.5.1

Откат кода сохраняет актуальные SQLite, owners, исходные key files, архивы/версии/медиа, задачи/напоминания, voice jobs/квоты, inbox/outbox/cursor. Схема не пересоздаётся, архив не переанализируется. Новые поля task payload старый reader игнорирует; экспериментальные search sessions истекают (их encrypted ranked snapshot старому reader неизвестен).

Сохранить точный Code rollback directory, выданный этим установщиком. Не подставлять произвольную копию/другой релиз.

```bash
sudo bash /opt/telegram-journal-releases/2.4.5.2/ops/install_candidate.sh --rollback /var/backups/telegram-journal-code/REPLACE_WITH_ACTUAL_DIRECTORY/code
sudo systemctl show telegram-journal -p ActiveState -p SubState -p MainPID -p ExecStart -p Description -p NRestarts
sudo journalctl -u telegram-journal -n 40 --no-pager
```

Rollback проверяет trusted paths и baseline2451 checksum, останавливает текущую службу/PID0, запускает prepare_rollback_2452 как journal, возвращает старые files/drop-ins и прежний root-owned runtime. В отличие от rollback2451→245 активные voice jobs НЕ отменяются: протокол совместим. После отката проверить /version, /tasks, /reminders, архив, /voice_status. Несколько задач остаются независимыми записями, но распознавание снова соответствует2451.

При повреждённом undo/ошибке проверки оставить службу остановленной; не править descriptor и не запускать второй polling. Full data restore из age backup — отдельная аварийная процедура: остановить, расшифровать в закрытый каталог, проверить bundle/integrity, восстановить оригинальные ключи и соответствующие SQLite вместе, исключить несовместимые WAL/SHM. Это может потерять события после снимка и не выполняется code rollback.

[Синтетическая migration→rollback→reupgrade](qa-2452/migration.json), [16 namespace installer cases](qa-2452/installer.json), [реальный age roundtrip synthetic bundle](qa-2452/backup-restore.json). Production restore NOT RUN.
