# Откат 2.5.2 RC

Кодовый откат возвращает точный ранее установленный 2.5.1.1 RC. Установщик сохраняет код, прежнюю конфигурацию systemd и зашифрованный снимок перед обновлением. Базы, ключи и очереди остаются на месте.

На VPS под администратором получите `rollback_directory` из защищённого статуса попытки. Подставьте его в команду.

```bash
/bin/bash /opt/telegram-journal-releases/2.5.2/ops/install_candidate.sh --rollback "$rollback_code"
systemctl is-active telegram-journal.service
systemctl show telegram-journal.service -p MainPID -p NRestarts -p ActiveState -p SubState
```

Штатный preflight останавливает возврат при неоднозначной доставке. Сохраните диагностику и обработайте этот случай отдельно. После завершения сверяйте /version, /runtime_status и сохранность одной известной записи. Дешифрование копии выполняется в разрешённой изолированной среде. Замена production-данных из снимка требует отдельного решения владельца.
