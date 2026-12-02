# Telegram Journal 2.5.0.3 RC

Final Runtime Stabilization & Emergency Recovery. Основа: `3467fd9931b46c3408dffa38c271f3bd5fab854c`, ветка `release/servercheap-2.5.0.3`.

Статус допуска: Фактический статус CI определяется отчётами GitHub Actions для итогового SHA. Production: NOT VERIFIED; агент его не изменяет.

Исправлены неполное восстановление legacy ingress, зависимость служебных команд от очереди профиля и противоречие Health V3 при изолированной lane. Никаких новых продуктовых функций.

Служебная очередь: максимум 256 неразрешённых отправок/2 MiB, не более 4096 пустых tombstones; TTL исходного ingress. UNKNOWN не вытесняется ради приёма новых запросов.

Управляющие `/version`, `/runtime_status`, `/help` имеют собственные encrypted durable queue и HTTP client, два одновременных запроса и общий с остальными отправками лимит 20 запросов/с. При неопределённой доставке автоматический повтор запрещён. Для обычных команд сохраняются прежние транзакции, account_update и durable outbox.

Recovery V4 проверяет commit markers и замкнутый набор транзакционных account handlers. Неопределённый административный эффект остаётся fenced; устаревшая read-only административная карточка получает явный REJECTED_SUPERSEDED. Cursor и исходный expires не меняются. Политика не сбрасывает TERMINAL/UNKNOWN целиком и не удаляет связь connection/owner.

Health V4 сохраняет причины отказа, разделяет runnable/blocked lanes, контроль, scheduler, внешнее API и готовность. DEGRADED означает частичную работоспособность, а не полное восстановление. Реальный локальный pipeline probe создаёт временный изолированный профиль, проходит handler/outbox/account_update дважды и проверяет отсутствие дубля; Telegram-подтверждение этим не имитируется.

Gate V4 проверяет стабильный PID/NRestarts, свежесть Health, независимый профиль, pipeline/control probes, безопасный прогресс и SQLite. DEGRADED не публикует receipt и объявление. При FAIL служба остановлена с точным отчётом и действиями оператора; автоматический возврат к известному неисправному коду запрещён.

Документы: [QA](QA_2_5_0_3.md), [допуск](DEPLOYMENT_READINESS_2_5_0_3.md), [инцидент](INCIDENT_ROOT_CAUSE_2_5_0_2.md), [установка](DEPLOYMENT_2_5_0_3.md), [откат](ROLLBACK_2_5_0_3.md).

Результаты: [P0, шесть systemd сценариев и архивная нагрузка](https://github.com/Lev1nskiy/telegram-journal/actions/workflows/qa-2503.yml?query=branch%3Arelease%2Fservercheap-2.5.0.3), [SIGKILL/SIGTERM и 1–50 профилей](https://github.com/Lev1nskiy/telegram-journal/actions/workflows/fault-soak-2503.yml?query=branch%3Arelease%2Fservercheap-2.5.0.3), [Search/Voice и 30 минут soak](https://github.com/Lev1nskiy/telegram-journal/actions/workflows/soak-2503.yml?query=branch%3Arelease%2Fservercheap-2.5.0.3). Нужны PASS и совпадение head_sha итогового коммита во всех трёх workflow; прежние запуски не заменяют эту проверку. JSON находятся в артефактах соответствующего запуска.

Для outbox 2.4.8 без send ledger отсутствие метаданных не считается отсутствием эффекта: существующие jobs получают UNKNOWN, сохраняются в исходной очереди и требуют ручного разбора. Автоматического повтора нет; Health остаётся DEGRADED, rollback guard отказывает. Это отличается от новых jobs, созданных после инициализации ledger.
