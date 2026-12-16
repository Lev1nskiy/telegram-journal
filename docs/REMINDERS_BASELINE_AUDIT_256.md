# Reminders 2.5.6 RC — Baseline Audit

Дата: 2026-12-16. Ветка: `opencode/2.5.6`. Основа: `6bfc861935fdf96cf27e2ce03a4bb41660963674` (docs-коммит после production 2.5.5.2 RC). Production 2.5.5.2 RC не изменялся.

## 1. Что проверено до изменений

Прочитаны текущие модули Reminders/Memory/NLP/UI/LLM/Voice: `journal_nlp.py`, `memory_eligibility.py`, `memory_tasks.py`, `journal_memory.py`, `memory_v5.py`, `memory_multitask.py`, `memory_pragmatics.py`, `memory_context_v3.py`, `journal_ui.py`, `journal_renderer.py`, `journal_commands.py`, `morning_briefing.py`, `voice_memory.py`, `voice_runtime.py`, `voice_intelligence.py`, `intelligence_contracts.py`, `intelligence_router.py`, `intelligence_context.py`, `intelligence_runtime.py`, `intelligence_compact.py`, `reminders`-тесты и benchmark-скрипты.

Исходная полная portable-регрессия Windows: **738/738 PASS** (0 fail, 0 errors, 0 skip, 202 c). Это исходное состояние до любых правок 2.5.6.

## 2. Найденные ограничения 2.5.5.2

1. Пользовательские режимы `strict/balanced/extended` и команда `/memory_mode` меняли допуск задач; новый продукт требует единого поведения без пользовательских режимов.
2. На 30 примерах со скриншотов исходный классификатор создавал **20/30** ложных задач для роли `peer` и **15/30** для `owner` (отчёт `docs/qa-256/baseline-reminders.json`). Контрастные пары проходили только **20/32** проверок роль-пример.
3. Старый путь `LegacyMemory.observe/resolve_context` и новый `TaskMemoryMixin` работали параллельно; исполнитель по умолчанию смешивался с владельцем, а третьи лица/собеседник не имели единого явного контракта `OWNER/COUNTERPART/JOINT/THIRD_PARTY/UNKNOWN`.
4. Не было единого side-effect-free слоя решений `IGNORE/CREATE_TASK/UPDATE_TASK/COMPLETE_TASK/CANCEL_TASK/DEFER_DECISION`, TTL отложенных решений и анти-спам группировки уведомлений из одного сообщения.
5. UI показывал `Исполнитель: владелец профиля` и `Без категории`; в `/tasks` не было группировки по срокам, массовых действий, помощника очистки и P0-кнопки полной очистки. Команды `/tasks_clear` в реестре не было.
6. Не было полной очистки активных задач с generation ID, watermark, tombstone-защитой от восстановления старых задач и отменой связанных очередей.
7. LLM-инфраструктура существовала только как shadow-слой (`intelligence_runtime.py`) и не имела отдельного строгого JSON Schema-контракта Reminders 2.0 с проверкой цитат, защиты от prompt injection и явного согласия для внешнего провайдера.
8. Не было синтетического benchmark-корпуса 2.5.6, 30 сценариев `CLEAR-001..030` и сравнительного отчёта baseline/candidate.

## 3. Исходные метрики на новом синтетическом корпусе

Корпус `qa/corpus256/` (4016 размеченных примеров и отдельные наборы, см. `docs/REMINDERS_BENCHMARK_256.md`; сверка — `docs/qa-256/corpus-audit-256.json`) прогнан на detached worktree исходного коммита `6bfc861`. Результат сохранён в `docs/qa-256/baseline-benchmark-256.json`. Дополнительно baseline 2.5.5.2 (`77b4933`) измерен на свежем независимом `qa/corpus256_final` (1353 labeled): full precision 0.850602, recall 0.678846, deferred recall 0.836667, casual FP 0.116323 (62/533), executor 0.656579, temporal suite 0.79, multi-task F1 0.89375 (`docs/qa-256/baseline-independent-256.json`).

| Метрика baseline 2.5.5.2 | Значение | Размер выборки |
|---|---:|---:|
| Precision (held-out labeled) | 0.878465 | 937 |
| Recall (held-out labeled) | 0.969412 | 937 |
| Recall явных отложенных поручений | 1.0 | 125 |
| Ложные задачи на бытовом общении | 0.138350 | 412 |
| Contrast pairs accuracy | 0.80 | 300 пар / 600 текстов |
| Executor accuracy | 0.89 | 300 |
| Temporal accuracy | 0.86 | 300 |
| Multi-task F1 | 1.0 | 200 |

## 4. Вывод

Требуется отдельный overhaul с единым Reminders Engine 2.0, структурными исключениями без blacklist слов, явным исполнителем, temporal/context/voice/LLM-слоями, анти-спамом, новой UI, полной очисткой списка, безопасной миграцией и измеримым синтетическим benchmark. Реализация и фактические результаты новой версии описаны в `docs/REMINDERS_ARCHITECTURE_256.md`, `docs/REMINDERS_BENCHMARK_256.md`, `docs/RELEASE_256.md`.
