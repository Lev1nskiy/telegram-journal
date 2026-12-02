# Независимые аварийные уведомления

`ops/emergency_notify.py` не запускает Runtime, getUpdates, owner_locks, основной outbox, поиск или Voice. Читает только зашифрованные state/реестр Accounts в SQLite mode=ro/query_only и оригинальные ключи, повторно применяет policy аудитории, service preferences, private-channel permissions и проверку BusinessConnection. Собеседники из архивов не используются; бизнес-чаты не получают отправки. В отсутствие подтверждённых фактов получатель исключается.

Запуск — root с защищённым Python и root-owned релизным файлом. HOME/BOT_TOKEN берутся из выбранной конфигурации службы либо существующего закрытого `.bot-token`; token не передаётся в argv и не печатается, HTTP exceptions не выводятся. Профили, queue и cursor не изменяются. Старый key 0644 допускается только внутри оригинального закрытого 0700 каталога ключей с корректным владельцем; writable key и открытый каталог отвергаются. Token-файл по-прежнему требует закрытых прав. Приватный ledger `/var/lib/telegram-journal-emergency` имеет root:root/0700, SQLite 0600, отдельный flock и ключ `(incident, kind, recipient)`; сохраняются статусы и digest текста, в stdout только агрегаты.

Режимы: `preview`, `dry-run`, `incident`, `recovery`, `status`, `report`. Обязательны `--bot-id` (публичный числовой ID бота) и `--incident-id` (не персональные данные). Preview/dry-run не обращаются к Telegram. Incident/recovery требуют `--confirm-send`, точно равный incident-id; recovery дополнительно требует `--confirm-recovery` после устойчивой проверки восстановления оператором. Инструмент не делает этот вывод из health автоматически.

Пример без отправки из проверенного stage:

```bash
sudo /opt/journal-runtime-2.5.0.1/bin/python -I /opt/telegram-journal-releases/2.5.0.1/ops/emergency_notify.py dry-run --bot-id BOT_NUMERIC_ID --incident-id outage-20261202
```

Только после отдельного разрешения оператора заменить dry-run на incident и добавить `--confirm-send outage-20261202`. Сообщение о восстановлении не отправлять до фактической устойчивой проверки. Agent не выполняет эти команды на VPS и не отправляет реальные сообщения.

Перед запросом запись SENDING фиксируется отдельно. После process crash она становится UNKNOWN_DELIVERY; такой результат и API_ACCEPTED не повторяются автоматически. HTTP 429 даёт RATE_LIMITED и допускает новый **ручной** запуск, не автоматический retry. 403/400 — окончательный отказ, timeout/5xx/невалидный ответ — UNKNOWN_DELIVERY. Лимит отправки — не чаще одного сообщения в секунду и один процесс. API_ACCEPTED не означает прочтение. Изменение текста для того же incident/kind отвергается.

Независимость и отсутствие изменения cursor проверяются синтетически, dry-run — в настоящем systemd-стенде. Реальные отправки и Telegram-доступность не проверены. Ledger хранит приватные recipient IDs только локально у root: его нельзя прикладывать к публичным отчётам; копирование/удаление требует отдельной политики владельца и не должно сбрасывать идемпотентность действующего инцидента.
