# Изменения 2.5.0.1 RC

- Устранён воспроизведённый повторный захват profile lock в administrative audience refresh.
- Исправлено сохранение BusinessConnection route до commit профиля.
- Добавлены ограниченные handler/work/HTTP/shutdown budgets, диагностика невложенных locks, raw executor fencing и исходный deadline записи.
- Сохранены durable ingress/FIFO/TTL/cursor и маркеры частичных administrative effects; неопределённая отправка не повторяется автоматически.
- Broadcast планируется и при постоянном ingress; аудитория обновляется ограниченно параллельно.
- Health V2 сохраняет строгие legacy thresholds и объясняет причины отказа агрегатами.
- Добавлены authentic dual-baseline offline installer, безопасный rollback guard, root runtime 2.5.0.1 и signed receipt.
- Подготовлен независимый root-only emergency notifier с read-only профилями, preferences, отдельным private ledger и ручным подтверждением.
- Добавлены incident/fault/recovery/load/soak/notifier проверки. Результат exact-head и ограничения перечисляются отдельно; production восстановление не заявляется.
