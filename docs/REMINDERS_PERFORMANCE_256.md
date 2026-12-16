# Reminders Performance 2.5.6 RC

## 1. Границы измерения

Замеры выполнены на локальной Windows-машине (portable functional, Python 3.12) на синтетических данных. Это не Linux production benchmark и не доказательство SLA VPS. Реальные Linux-проверки и нагрузочный soak выполняются отдельно владельцем/CI.

## 2. Фактические замеры

- Полный benchmark 2.5.6 (`qa/benchmark_reminders_256.py`, все 10 наборов: 4016 labeled + 300 contrast + 300 executor + 300 temporal + 200 multi-task + 500 scenarios + 200 clarifications + 200 voice + 100 anti-spam + 50 cleanup) — **24.594 c** общего времени в финальном локальном запуске (см. `docs/qa-256/benchmark-256.json`, поле `seconds`). Внутри создаётся один временный зашифрованный профиль и удаляется после завершения; production не используется.
- 30 сценариев `CLEAR-001..030` (`qa/clear_scenarios_256.py`) — 30/30 PASS, выполняются на изолированных временных профилях; отчёт `docs/qa-256/clear-scenarios-256.json`. Массовая очистка `qa/clear_mass_256.py` — 9/9 PASS (13.297 c вместе с подготовкой; 0/1/10/100/1000 задач — 0.204/0.031/0.047/0.359/3.625 c; 1000 задач 3.625 c), отчёт `docs/qa-256/clear-mass-256.json`.
- Portable-регрессия Windows: 770/770 PASS (68 модулей, 6 исключённых POSIX-модулей/кейсов, ~209 c), включая `CLEAR-001..030`, LLM schema/fallback, UI, anti-spam и 4 новых deployment-receipt теста `qa/test_deployment_256.py`; точное время и SHA фиксируются в `dist/2.5.6/reports/regression-portable-windows.json` финального прогона. Linux CI `regression` — 804/804 PASS, 0 fail/errors/skip; `lifecycle` — 40/40 PASS (включая `deployment_smoke` 36/36 и изолированный deployment receipt), метрики изолированной репетиции на 1353 строках — в `dist/2.5.6/reports/lifecycle-metrics-256.json` (не production SLA).
- Синтетические проверки digest/voice: `digest_quality_256.py` — 4/4 групп PASS, `voice_quality_256.py` — 12/12 positive + 8/8 negative, 12/12 parity; LLM mock 20 вызовов — mean 0.0736 мс / p95 0.1078 мс (только локальный mock-транспорт, не внешний провайдер).

## 3. Бюджеты и защитные ограничения

- Текст сообщения ограничен 1200 символами в контекстных/классификационных проверках; длинные транскрипты сегментируются bounded-способом (`memory_multitask.segments`, не более 12 частей).
- Контекст: до 50 событий/сессий, TTL не более 3600 c (если настройка пользователя не меньше), ограничение по количеству сообщений/часам; окно контекста не сканирует весь архив.
- LLM: локальный/внешний вызов ≤5 c, payload ≤12288 байт, ответ ≤16384 байт, `max_tokens=220`, контекст ≤6 сообщений и ≤4 задач; при ошибке/таймауте немедленный deterministic fallback.
- Активные задачи: лимит 200 на профиль (как в 2.5.5.2), кандидаты — не более 20; массовая очистка работает одной SQLite-транзакцией.
- Диагностика — только upsert-счётчики по индексу `(scope,name)`, без роста пропорционально текстам сообщений; tombstones имеют TTL (не менее 30 дней или deadline задачи) и очищаются по индексу expiry.
- External LLM по умолчанию отключён; сетевых вызовов при обработке сообщений нет, кроме явно включённого local/remote advisor и существующего Groq ASR для голосовых.
