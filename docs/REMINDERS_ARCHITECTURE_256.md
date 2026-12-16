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
