# Аудит архитектуры 2.5.1

Основа: b0d5127d3c65f4829d13eb1e2936aa97c111e33b, private repository. Baseline: PASS, 453/453 без skips, шесть systemd upgrade/backup/restore/rollback, четыре SIGKILL/SIGTERM, 30 минут mixed soak1800.001с / два рестарта /32 API429. Доказательства: ../outputs/hotfix-2503/evidence (в рабочем комплекте), Actions46967690754/46967690811/46967777655. Сообщённый владельцем production VERIFIED — историческое подтверждение владельца; текущий VPS агентом не исследовался.

## Фактический pipeline

Runtime.ingest атомарно сохраняет зашифрованный inbox и cursor. process_row маршрутизирует событие и через owner gate вызывает apply_event. В apply синхронный bot.handle работает в транзакции профиля с account_update; внешние действия — через durable queue и jr_sends. SQLite-соединения принадлежат worker thread. Длительный поиск уже использует SearchQueryDeferred и read-only export connection вне owner lock. ControlPlane имеет отдельный encrypted outbox и HTTP client с общим rate budget; его нельзя связывать с inference.

Memory: TaskMemoryMixin._observe_one вызывает journal_nlp.classify/temporal, проверяет access, epoch и исходный timestamp; jm_tasks хранит зашифрованный item, jm_sources/jm_parts — HMAC-связи и идемпотентность, deadline обеспечивает retention, projection сохраняет совместимость rollback. Разделение действий — memory_multitask, eligibility/cross-message logic уже существует. Ложные срабатывания нельзя исправлять простым blacklist мата или заменой всего движка.

DeepSearch.run_query объединяет LexicalSearchProvider и SemanticSearchProvider в HybridSearchProvider: E5 INT8, точные совпадения защищены от вытеснения, RRF и пороги, read_source/matches повторно проверяют владельца, scope, TTL, digest и фильтры. UI хранит encrypted ds_session, opaque token/revision, повторная авторизация на каждом callback и перед доставкой. Сейчас список создаёт повторяющиеся Контекст/Источник и тяжёлое общее меню — это конкретная точка изменения. Пагинация, фильтры, exact fallback и алгоритм поиска сохраняются.

## Интеграционные границы

Morning Briefing использует memory.rows + ui.task_allowed и тот же queue/jr_sends. Планирование — в maintenance профиля, ограниченная выборка/один job в сутки; перед отправкой нужна повторная актуализация списка. Никакой новой таблицы задач. Настройки и daily receipt отдельны для профиля; encrypted payload, HMAC idempotency key, timezone Europe/Moscow, configurable late window.

Intelligence: отдельный Unix socket service; только минимальный разрешённый контекст, без SQLite/ключей/Telegram token. В main runtime сначала claim разрешённых refs через work, затем inference без owner lock, затем повторная проверка digest/revision/TTL в короткой транзакции. По умолчанию BASELINE/SHADOW; автоматическая мутация от LLM запрещена до доказанной полезности на holdout. Ошибки LLM меняют intelligence health, а не скрывают/ломают Health V4. Повторный запрос ограничен deadline и circuit breaker.

## Риски и обязательные проверки

Не выполнять inference внутри _observe_one/SQLite transaction. Не создавать unbounded executor или по циклу на профиль. Исключить сырой prompt/response из постоянных логов. Источники и персональные исправления удаляются вместе с archive/privacy policy. Задачи/сроки, отсутствующие в источниках, не могут создаваться из model output. Callback UI должен ссылаться на стабильный снимок результатов, а не на заново сжатый visible list после удаления источника. Daily receipt нельзя выставлять как фактическую доставку до ответа API; UNKNOWN не повторяется. При настройке timezone календарный daily key сохраняется и проверяется отдельно от расписания.

Исследование моделей и ресурсные измерения: NOT VERIFIED до фактических запусков. Local Windows16GiB/6physical12logical — стенд, не VPS3.8GiB. Целевые метрики не обозначаются достигнутыми заранее.