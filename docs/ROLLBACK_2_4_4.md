# Откат 2.4.4 → 2.4.3

Используется точный путь `Code rollback directory`, который напечатает установщик. Нельзя подставлять произвольный каталог или старую базу. Ниже CODE_ROLLBACK_DIR — этот путь вида `/var/backups/telegram-journal-code/release-XXXXXXXX/code`.

```bash
sudo bash /opt/telegram-journal-releases/2.4.4/ops/install_candidate.sh --rollback CODE_ROLLBACK_DIR
sudo systemctl status telegram-journal --no-pager
sudo journalctl -u telegram-journal -n 60 --no-pager
sudo systemctl show telegram-journal -p User -p ExecStart -p Description -p MainPID -p NRestarts
```

Установщик проверяет root ownership всего undo-набора и контрольные суммы настоящей 2.4.3, останавливает единственный polling, применяет проверенный code-only undo, возвращает сохранённые 99-journal-runtime.conf и zz-journal-description.conf, выполняет daemon-reload/start. Старый `/opt/journal-runtime-2.4.3` не удаляется. Код кандидата не выполняется как root из journal-writable окружения.

SQLite, токен, ключи, cursor/inbox и новые события остаются текущими. 2.4.3 читает scheduled-проекцию; задачи без срока временно не видны в её интерфейсе, но остаются зашифрованными до retention/удаления. Старое выключение Memory/удаление архива очищает и новые task payload через SQL trigger. После возврата в 2.4.4 checkpoint согласует изменения старой scheduled-проекции, предотвращая повторную доставку уже потреблённого напоминания.

Регистрация меню находится в Telegram, а не в SQLite: code-only rollback не откатывает её автоматически. В 2.4.3 новые /tasks и кнопки недоступны; удали/замени список команд через BotFather → /mybots → существующий бот → Edit Commands либо возвращай 2.4.4 после исправления. Это известная граница отката UX, не потеря данных. Старые кнопки не должны использоваться до повторной проверки версии.

При сбое start не запускай вручную второй процесс. Сохрани вывод фазы установщика и journalctl без секретов. Полный root/systemd/age rollback на ServerCheap этой сборкой автоматически не проводился; локально проверены code-only undo и чтение мигрированных данных старым кодом.
