# Observation Plan — 2.5.7.1 RC

## Команда (read-only, после установки владельцем)
```bash
sudo bash /opt/telegram-journal-releases/2.5.7.1/ops/observe_2571.sh   --app /opt/telegram-journal/app   --output /home/journaladmin/observe-2571.jsonl   --interval 300 --duration 86400
```
Скрипт не запускает/не останавливает службу, не пишет в `/opt`/`/etc`/`/var/lib` (кроме разрешённого файла наблюдения в home), не сохраняет тексты сообщений/секреты. Он снимает: systemd active/substate/NRestarts/MainPID, RSS/CPU ticks, health JSON только по разрешённым агрегированным ключам, log_lines/errors за окно, размеры SQLite/WAL, malformed health.

## Критерии завершения
- Файл содержит event `OBSERVATION_COMPLETE` с `elapsed_seconds >= 86400`; статус `OBSERVATION_COMPLETE` допустим только после фактического времени (не ускорять/не подменять).
- В течение 24 ч: служба active/running, `NRestarts=0`, Health `HEALTHY/READY` без reasons, `log_errors_recent=0`, нет `Traceback|CRITICAL|FATAL|database is locked|disk I/O error`, очереди/размеры БД стабильны без неограниченного роста, RSS без устойчивого роста, поиск/напоминания/архив работают.
- При отклонении: зафиксировать время/агрегаты, проверить backup/rollback-каталог, при необходимости откатить код командой `rollback`, не удаляя новые пользовательские данные.

## Статус
До фактического выполнения владельцем: `NOT_VERIFIED`. Локальный 120-секундный soak не заменяет 24h production observation.
