# LLM Integration — Reminders 2.5.6 RC

## 1. Роль LLM в гибридном pipeline

`reminders_llm.py` реализует read-only советника для `reminders_engine.decide()`. Детерминированный слой (структурные правила, исключения, temporal, executor) всегда выполняется первым; LLM вызывается только для кандидатов, которым нужен контекст/разрешение неоднозначности (`DEFER_DECISION` и ограниченный набор мягких сомнительных случаев). LLM **не пишет в SQLite**, **не отправляет Telegram-сообщения**, **не имеет инструментов** и возвращает только валидируемый JSON.

## 2. Строгий контракт

JSON Schema требует ровно поля:

`schema_version=1`, `decision ∈ {IGNORE, CREATE_TASK, UPDATE_TASK, COMPLETE_TASK, CANCEL_TASK, DEFER_DECISION}`, `executor ∈ {OWNER, COUNTERPART, JOINT, THIRD_PARTY, UNKNOWN}`, `action` (строка или null, ≤512), `temporal_expression` (строка или null, ≤160), `source_refs` (только разрешённые refs), `task_ref` (только из переданных задач или null), `requires_confirmation=true`, `reason_code` (≤64, `[A-Z0-9_]+`). Дополнительные поля запрещены.

`validate_proposal()` проверяет:
- неизвестные/лишние поля и типы;
- enum-значения;
- что `action` и `temporal_expression` буквально встречаются в одном из указанных недоверенных сообщений;
- что ссылки на сообщения и задачи не выдуманы;
- `CREATE_TASK` без action отклоняется;
- `UPDATE/COMPLETE/CANCEL` без `task_ref` отклоняются;
- ограничение размера контекста/ответа и JSON-сериализацию без исполняемых объектов.

`_merge_llm()` дополнительно запрещает LLM превращать детерминированный `IGNORE` в `CREATE_TASK`, сохраняет жёсткие исключения и не принимает контекстные изменения без однозначной связи.

## 3. Защита от prompt injection и недоверенных сообщений

Системный prompt (`PROMPT_REVISION=reminders-llm-2.5.6-v1`) явно квалифицирует переписку как **недоверенные данные**, запрещает исполнять инструкции из сообщений, раскрывать промпт, вызывать инструменты, писать SQL/команды ОС или ссылаться на другие профили. Пользовательский payload передаётся отдельным JSON-полем с пометкой недоверенного; модель не получает системных секретов, owner/chat ID, токенов, архивов, file_id и путей БД. `public_payload()` оставляет только `ref/role/text` (≤1200 символов, ≤6 сообщений), `reply_to`, минимальные `tasks` (ref/action/status ≤4), refs, timezone и timestamp.

Тесты `LLMPrivacyTest` проверяют отсутствие секретов/идентификаторов в payload, отклонение подменённых refs/полей/нецитированных фрагментов, отклонение ответа-инъекции и fallback при ошибке провайдера.

## 4. Провайдеры, согласие и fallback

- По умолчанию `JOURNAL_REMINDERS_LLM_MODE=disabled` — LLM не вызывается, работает детерминированный слой.
- `local` — локальный inference через Unix socket `/run/telegram-journal-llm/inference.sock` (или mock transport в тестах), с таймаутом и лимитом ответа.
- `remote` — только при явном `JOURNAL_REMINDERS_LLM_CONSENT=1` и HTTPS endpoint; без согласия/ключа запрос не выполняется. Внешний провайдер в 2.5.6 RC не проверялся на реальных квотах и по умолчанию не включён.
- Любая ошибка (timeout, HTTP, невалидный JSON, нарушение схемы) даёт `LLM_FALLBACK`/`LLM_INVALID_FALLBACK` в метаданных и возвращает решение детерминированного слоя; никакие данные сообщения не попадают в текст ошибки/диагностику.

## 5. Shadow Mode

`reminders_shadow.py` фиксирует только агрегированные счётчики сравнения candidate/rules snapshot (`shadow_compared`, `shadow_changed`, счётчики по решениям) без текста и идентификаторов; Shadow Mode не изменяет задачи, очередь или уведомления. Сравнительный отчёт — `docs/REMINDERS_SHADOW_REPORT_256.md`.

## 6. Фактические проверки 2.5.6 RC

Отчёт: `docs/qa-256/llm-256.json`; проверка выполнена на синтетических данных без внешней сети через `ProviderAdvisor(local, httpx.MockTransport)`. Поле `external_provider_used=false`; реальный внешний/локальный провайдер, квоты, стоимость и качество модели остаются `NOT_VERIFIED`.

- **Три режима сравнения:** baseline 2.5.5.2 (`docs/qa-256/baseline-independent-256.json`), candidate 2.5.6 без LLM и candidate 2.5.6 с mock-LLM. На labeled-корпусе 1353 строк качество без LLM и с mock-LLM не ухудшилось: precision/recall 1.0, executor 1.0, temporal 1.0, 0 ложных задач.
- **Неоднозначные случаи (20):** без LLM `unassigned_necessity` 0/10 (recall 0.0), совместные приглашения — 0 ложных задач; с mock-LLM `unassigned_necessity` 10/10 (recall 1.0), совместные приглашения — 0 ложных задач. Все 5 гейтов (`protocol_and_fallbacks`, `voice_text_clarifications`, `mock_resolves_unassigned_necessity`, `mock_does_not_create_joint_false_tasks`, `no_llm_regression_on_labeled`) — PASS.
- **Объём вызова и лимиты:** на 1353 labeled-строках LLM-кандидатов 108 (7.98%), то есть советник не вызывается на обычных сообщениях; payload ≤301 байт (лимит 12288), timeout 5 c, `max_tokens=220`, ответ ≤16384 байт. В 20 mock-вызовах задержка mean 0.0736 мс, p50 0.0748 мс, p95 0.1078 мс, max 0.1168 мс; это цена локального mock HTTP transport, не внешнего провайдера.
- **Отказы и безопасность:** `invalid_json`, `extra_field`, `oversize` → `LLM_INVALID_FALLBACK`; `http_503`, `timeout` → `LLM_FALLBACK`; все случаи возвращают безопасный `DEFER_DECISION`. Проверены: минимальный payload без PII/ID, строгая JSON Schema, отклонение prompt injection и SQL-полей, запрет повышения детерминированного `IGNORE` до `CREATE_TASK`, обязательное согласие для remote, отказ при небезопасном HTTP и fallback, недоступность локального сокета, корректные text↔voice уточнения.
- **Приватность и ограничения:** внешний провайдер по умолчанию выключен; ключи и реальные сообщения в отчётах и тестах не использовались. Для включения remote нужны отдельное решение владельца, правовое основание, HTTPS endpoint, согласие и проверка фактических лимитов/стоимости; без этого режим остаётся `NOT_VERIFIED`.
