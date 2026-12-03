# Диагностика долгой установки

Каноническое root-only хранилище находится в `/var/lib/telegram-journal-deployment-logs`; `/var/log/telegram-journal/deployments` — проверяемый alias. Это поддерживает стандартный group-writable `/var/log` Ubuntu без изменения его общих прав. Статус читает канонический путь. Каждая попытка получает UUID и защищённый каталог `/var/log/telegram-journal/deployments/<UUID>`: status.json, operator.log, diagnostic.log. Сохраняются SHA, PID/starttime, этап, heartbeat, durations, exit code, режим, receipt и rollback path. Подробный вывод pip/тестов скрыт из обычной консоли, но доступен root.

Установщик показывает этапы, реальный N/M и heartbeat каждые десять секунд. Долгая тишина теста не означает зависание и не разрешает перезапуск службы.

Из второй SSH-сессии:

```bash
sudo /usr/bin/python3 /opt/telegram-journal-releases/2.5.1.1/ops/deployment_status.py --json
```

При конкурирующих попытках укажите `--attempt UUID` из первой консоли. Статус read-only, учитывает PID reuse и дочерний процесс. При потере wrapper/heartbeat без подтверждённого завершения выводится UNKNOWN_FINAL, не PASS. Exit code дочернего установщика сохраняется; AVAILABLE_DEGRADED не превращается в успешный receipt. Журнал не содержит argv токена и текста пользовательских диалогов.
