# Контролируемый откат 2.4.5.1 → 2.4.5

Откат кода сохраняет актуальные SQLite, ключи, архивы, задачи, очереди и polling cursor. Полный data restore — отдельная аварийная процедура и не является штатным rollback.

Сохраните точную строку `Code rollback directory:` из успешного установщика, например `/var/backups/telegram-journal-code/release-XXXXXXXX/code`. Подставляйте реальный путь, а не этот образец.

```bash
sudo bash /opt/telegram-journal-releases/2.4.5.1/ops/install_candidate.sh   --rollback /var/backups/telegram-journal-code/REPLACE_WITH_ACTUAL_DIRECTORY/code
sudo systemctl show telegram-journal -p ActiveState -p SubState -p MainPID -p ExecStart -p Description -p NRestarts
sudo journalctl -u telegram-journal -n 40 --no-pager
```

Защищённый stage, новый root-owned runtime и исходный undo set должны оставаться на диске. Установщик проверяет доверенные пути и authentic baseline rollback-кода; останавливает службу и требует MainPID=0; отменяет активные voice jobs и освобождает queue slots, сохраняя уже зарезервированные квоты и terminal states. Отменённые облачные запросы не переотправляются автоматически. Затем возвращаются прежние код и systemd drop-ins.

Старый 2.4.5 снова использует собственное поведение переключателей; исторические записи разрешений не переписываются для имитации новой концепции. Это ожидаемое различие версий. Текущие задачи сохраняются, но новые возможности 2.4.5.1 отсутствуют после отката.

При ошибке checksum/undo или невозможности остановить процесс не запускайте второй polling. Повреждённый rollback descriptor приводит к отказу; не правьте его вручную. Сохраните stderr с фазой, проверьте `systemctl status` и дисковое пространство. В namespace-тесте повреждённый undo оставляет службу остановленной.

Реальный age roundtrip на синтетических SQLite/ключах прошёл: [backup-restore.json](qa-2451-backup-restore.json). Production backup и приватный age identity здесь не использовались. Для полного data restore сначала остановите службу, расшифруйте выбранный backup приватным age identity в закрытый каталог, проверьте состав/целостность, восстановите оригинальные ключи и соответствующие SQLite вместе. Не накладывайте старые базы поверх работающего процесса и не оставляйте WAL/SHM от другой базы. Такой restore может утратить события после снимка и требует отдельного разбора, поэтому автоматизирован только code rollback.
