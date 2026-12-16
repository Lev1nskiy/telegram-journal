# Reminders Engine 2.0 — архитектура 2.5.6 RC

## 1. Поток обработки

```
Telegram text / ASR transcript (source_type=voice|text)
        │
        ├─ сегментация многосоставных сообщений (memory_multitask.segments)
        ├─ bounded Context Engine v3 / Context 2.0 wrapper (TTL, reply, author, chat/cid isolation)
        ├─ нормализация и прагматика (semantic_text, exclusion, structural rules)
        ├─ temporal 2.0 (время сообщения, Europe/Moscow по умолчанию, диапазоны, условные сроки)
        ├─ гибридный советник LLM (read-only JSON Schema, только для DEFER/сомнительных, опционально)
        ▼
Reminders Engine 2.0 — reminders_engine.decide / decide_many
  IGNORE | CREATE_TASK | UPDATE_TASK | COMPLETE_TASK | CANCEL_TASK | DEFER_DECISION
  executor: OWNER | COUNTERPART | JOINT | THIRD_PARTY | UNKNOWN
        │
        ▼
Task Memory (memory_tasks.py) — единственный владелец записи в SQLite и очереди
  - CREATE_TASK → PENDING/SCHEDULED/NEEDS_CONFIRMATION (кандидат без уведомления)
  - DEFER_DECISION → TTL=1800 c, тихий кандидат, без уведомления
  - UPDATE/COMPLETE/CANCEL → существующая задача по bounded context
  - IGNORE → нормальный результат, ничего не создаётся
        │
        ├─ Anti-Spam: memory_seen, action_key, group_key, tombstones, watermark
        ├─ UI 2.0: компактная карточка, кнопки, /tasks, /tasks_clear, помощник очистки
        ├─ Morning Briefing 2.0: независимое приветствие 07:00 МСК
        └─ Diagnostics: только агрегированные счётчики без текста/ID
```

## 2. Новые и изменённые модули

| Модуль | Назначение |
|---|---|
| `reminders_engine.py` | Side-effect-free контракт решений, единый hybrid pipeline, `decide()`/`decide_many()`, TTL DEFER, маппинг исполнителей, безопасное слияние LLM-предложения. |
| `reminders_llm.py` | Строгая JSON Schema, системный prompt с недоверенными сообщениями, минимальный payload, локальный/внешний провайдер с таймаутами и согласием, валидация цитат, fallback. |
| `reminders_shadow.py` | Shadow Mode: сравнение candidate/rules snapshot только счётчиками, без изменения задач и без текста в диагностике. |
| `journal_nlp.py` | Удалены пользовательские режимы из поведения (`classify` uniform); добавлены диапазоны (`с 10:00 до 12:00`, `между 14 и 16`), `в течение`, `до конца недели`, условные сроки, аккуратное удаление временных остатков из action. |
| `memory_eligibility.py` | Структурные исключения (вопросы/информация, негативные просьбы, социальные/бытовые состояния, третьи лица), Promise/Deliverable-логика, запрет invite-only joint plans, единый `UNIFORM_MODE`. |
| `memory_v5.py` | Локальные немедленные просьбы (включая префиксы `Пожалуйста/Слушай`), единый refine без режимов. |
| `memory_tasks.py` | Хранение executor/reason_code/deferred_until/group_key, анти-спам, grouped notification, `/tasks_clear`, атомарная очистка, tombstone/watermark/generation, cleanup assistant, диагностика, вызов Shadow Mode. |
| `memory_pragmatics.py` | Расширены дискурсивные префиксы, устойчивые исключения сарказма/гиперболы (без blacklist мата/слов). |
| `journal_renderer.py` | Компактная карточка задачи, скрытие шумных полей, группировка `/tasks` по срокам, пагинация, `Очистить все задачи`, `Массовые действия`, `Помощник очистки`. |
| `journal_ui.py` | Кнопки `[Выполнено] [Изменить] [Подробнее] [Это не задача]`, раскрытие второстепенных действий, подтверждение очистки, массовые действия, cleanup UI, `/tasks_clear`. |
| `journal_commands.py` | Удалена `/memory_mode`; добавлена `/tasks_clear`. |
| `morning_briefing.py` | Сохранено независимое приветствие 07:00 МСК; после очистки задач пустой вариант продолжает отправляться, дубли исключены daily key. |
| `voice_memory.py` / `voice_runtime.py` | Существующая транскрипция после аудита идёт в тот же Memory pipeline; `source_type=voice` сохраняется, паритет с текстом проверен 200 голосовыми сценариями. |
| `ops/migrate_256.py` | Идемпотентная проверка открытия профилей 2.5.6 без автоочистки. |

## 3. Исполнитель

`OWNER` — владелец профиля; `COUNTERPART` — собеседник; `JOINT` — совместная договорённость; `THIRD_PARTY` — третье лицо; `UNKNOWN` — недостаточно данных. Владелец не назначается по умолчанию: фраза «Он должен…», «Ему нужно…», «Я завтра отправлю…» от собеседника и т.п. не становится задачей владельца. Задачи `COUNTERPART`/`THIRD_PARTY` не попадают в `rows()` и «Мои задачи»; ручное исправление владельцем остаётся видимым и помечается `user_corrected`.

## 4. Хранение и совместимость

Схема расширена аддитивно в `init_tasks()`: `jm_tombstones`, `jm_diagnostics`, `jm_clear_log`, `jm_feedback`, маркер `jm_meta.engine2`. Существующие `jm_tasks`, `jm_sources`, `jm_parts`, очередь, архив, Story Insights/Vault, согласия и настройки брифинга не переписываются. Старые задачи не очищаются автоматически. Rollback старого кода читает те же таблицы; удалённые задачи отсутствуют, `memory_seen`/tombstones блокируют повторное создание.

## 5. Безопасность и приватность

- LLM не пишет в БД и не отправляет сообщения; результат — только валидированные данные, применяемые Task Memory.
- Жёсткие исключения и правило «LLM не может превратить детерминированный IGNORE в CREATE_TASK» сохраняются.
- Внешний LLM отключён по умолчанию, требует явного согласия и HTTPS; локальный сокет ограничен доверенным путём.
- Диагностика содержит только агрегированные счётчики и номера поколений; тексты, ID чатов/пользователей и имена не логируются.

## 6. Финальная верификация 2.5.6 RC

- **Windows portable:** `qa/local_qa_2511.py` — 770/770 PASS (0 fail/errors/skip), только `PORTABLE_FUNCTIONAL`; отчёт комплекта `dist/2.5.6/reports/regression-portable-windows.json`.
- **Linux CI на точном финальном SHA:** `regression` (804/804, `NATIVE_REGRESSION`, 0 excluded), `memory` (benchmark, clear scenarios, clear mass, digest, voice, UX, independent final, LLM mock, corpus audit, baseline на `77b4933`) и `lifecycle` (40/40 проверок, включая `deployment_smoke` 36/36 и изолированное формирование signed test receipt без production-путей) — PASS; отчёты и run/job/artifact ID — в `dist/2.5.6/reports/ci-run.json` и `reports/linux-rehearsal-256.json` / `lifecycle-metrics-256.json`.
- **Независимый корпус `qa/corpus256_final`:** 1353 labeled + suite-файлы (temporal 100, multitask 80, clarifications 60, scenarios 40, voice 60, antispam 40, cleanup 30), manifest SHA-256 `66917dbb0be24bb8b470ddad47bd5f605400f1aa795a9ba42220e91800f0aa6c`, 0 нормализованных дублей и 0 пересечений с `qa/corpus256`/`corpus256_independent`. Результаты: full precision/recall 1.0, held-out 1.0, deferred 300/300, casual FP 0/533, executor 760/760, temporal 420/420 + suite 100/100, multi-task F1 1.0 (80 строк), clarifications 60/60, scenarios 40/40, voice 60/60 parity 1.0, antispam 40/40, cleanup 30/30, leakage 0; 10/1353 и 4/315 `past_report` дают lifecycle `COMPLETE_TASK` (decision accuracy 0.992609/0.987302, ложных задач нет). Baseline 2.5.5.2: precision 0.850602 / recall 0.678846, casual FP 0.116323, executor 0.656579, temporal suite 0.79, multi-task F1 0.89375.
- **Дополнительные гейты:** `qa/clear_mass_256.py` 9/9 PASS (0/1/10/100/1000 задач); `qa/digest_quality_256.py` PASS (07:00 МСК = 04:00 UTC, пустой/заполненный/после очистки, restart, 429/timeout); `qa/voice_quality_256.py` PASS (transcript gates, 12/12 positive, 8/8 negative, 12/12 parity, clarifications, replay/изоляция); `qa/ux_audit_256.py` 25/25 PASS (17 payload, Custom Emoji compose, без технических полей/режимов чувствительности); `qa/evaluate_reminders_llm_256.py` PASS (mock-only, external provider NOT_VERIFIED; 10/10 unassigned necessity с mock против 0/10 без, 0 joint false tasks, 108/1353 кандидатов).
- **Ограничения:** Windows-прогон не заменяет Linux/production; Linux lifecycle — изолированная синтетическая репетиция baseline `77b4933` → 2.5.6 (install, backup/restore/decrypt, migrate+идемпотентность, Health/Recovery, restart, crash recovery, rollback guard/rollback/reinstall, key integrity), не production VPS. Реальные Telegram-клиенты, живой Groq ASR/голос, внешний LLM и production-нагрузка остаются `NOT_VERIFIED`/Live QA владельца; корпуса синтетические (исходный `qa/corpus256` содержит 144 группы нормализованных дублей, финальный — 133 near-duplicate пары шаблонных вариаций при 0 нормализованных дублях).
