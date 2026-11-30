# Откат 2.4.3 → 2.4.2

Используется только точный новый code rollback directory, напечатанный установщиком 2.4.3. Не подставляй путь rJCW3qlo из предыдущей установки: он относится к её исходной версии.

```sh
sudo env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin HOME=/root \
  /bin/bash --noprofile --norc /opt/telegram-journal-releases/2.4.3/ops/install_candidate.sh \
  --rollback /var/backups/telegram-journal-code/RELEASE_DIRECTORY_FROM_NEW_INSTALL/code
sudo systemctl show telegram-journal -p ActiveState -p MainPID -p ExecStart
sudo journalctl -u telegram-journal -n 40 --no-pager
```

Подставить напечатанный установщиком путь обязательно. Скрипт проверяет root-владение и неизменность выбранного undo set, останавливает единственный процесс, восстанавливает публичные файлы и точный прежний 99-journal-runtime.conf и прежний zz-journal-description.conf (либо удаляет новый), перечитывает systemd и запускает службу. Текущие базы, новые сообщения, ключи и inbox сохраняются. Старые 10-runtime.conf/description.conf не удаляются. Прежняя 2.4.2 должна запуститься со своим runtime; проверь /version.

При автоматическом отказе установки recovery сначала останавливает кандидат. Если остановка или восстановление невозможны, служба остаётся остановленной, причина печатается; повторный polling не запускается.

Автономно проверены file-controller rollback и чтение мигрированных тестовых профилей настоящей 2.4.2. Полный systemd/root и age-decrypt/restore требуют живой проверки. Не подменять текущие базы старым snapshot: это теряет события и может вернуть прежние разрешения. Новый jn_dialogs остаётся дополнительной таблицей, старый код его игнорирует. Автоматические native active policies старый код продолжит читать как active. Возврат к 2.4.1 этим установщиком не поддерживается.
