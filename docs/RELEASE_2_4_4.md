# Telegram Journal 2.4.4 RC — Intelligent Memory & Command UX

Ветка release/servercheap-2.4.4; база release/servercheap-2.4.3, SHA 3b3fbfc8526f7f2d15d574152f579e3596338372, PR #6. Итоговый SHA определяется опубликованным head ветки/PR; он сообщается отдельно, чтобы не создавать самоссылочный checksum. Новый PR направлен в исходную ветку 2.4.3, автоматического merge в main нет. Рабочий VPS не обновлялся.

## Реализация

Причины ограничений 2.4.3 подтверждены кодом: фиксированные COMMITMENT/UNCERTAIN/CONFIRMATION, точные поддержанные часы, sender==owner, обязательный due, старый MAX_PENDING=50 и Moscow. Сохранён legacy точный парсер/контекст, поверх него введены bounded pymorphy3, local guarded TF-IDF/Logistic, исполнители обеих сторон, контекстные фрагменты, расширенные сроки и IANA timezone. Task без срока отделён от Scheduled Reminder. Источник сохраняется во всех выводах, кнопки авторизуются по owner/revision и реальному bot origin. Меню из 28 публичных команд связано с dispatch и /help.

Зашифрованные task payload, HMAC source/queue/privacy indexes, retention, идемпотентность и совместимая scheduled-проекция сохраняют данные 2.4.3. Privacy SQL trigger работает и при откате старого кода. Один polling, async HTTPX, durable inbox, независимые account workers/ограниченные pools, WAL, фоновые экспорты, retries, health и текущая модель доступа сохранены. Дополнительный ledger/HTTP API/Mini App не добавлены.

## Доказательства и границы

138/138 unittest в чистом runtime, без FAIL/SKIP; baseline 100/100. Реальная миграция двух синтетических baseline-профилей и old-code read/reconciliation — PASS. Context 160/160 вариантов; Temporal 41/41. Grouped template test P/R/F1 1.000; дополнительный 40-case challenge после известного исправления (теперь regression) P=1.000, R=0.900, F1=0.947. Исходный FP и два остающихся FN раскрыты. Это не точность на живой переписке.

Paired burst 2–100 и отдельные task loads выполнены. Стандартные короткие NLP/контекстные цели достигнуты в измеренных примерах; p95 команды >1 с при 25–100 burst из-за сохранённого лимита отправки. RAM/CPU и ранний рост RSS не скрыты. Длительный plateau, full privileged install/age recovery и Live QA 2.4.4 не подтверждены.

## Нереализованное и долг

- Полное понимание риторики/сарказма, всех опечаток/имён, нескольких действий/сроков и сложных временных интервалов. Пропускаются, в частности, «Не мог бы ты передать документы?» и «Оплатишь интернет завтра?».
- Добровольный feedback corpus/онлайн-адаптация: действия управляют задачей, обучение по переписке не запускается.
- Общая жёсткая дисковая/регистрационная квота, новый Event Storage/Diff Engine/Media abstraction/DataLifecycleManager и Backend API: аудит/рекомендации, не внедрённые сервисы.
- Сквозное exactly-once Telegram delivery, автоматический rollback уже заданного меню, полный recipients lookup официальным HTTP API не обещаются.
- Полный живой QA Search/ZIP/CSV/медиа остаётся отдельным протоколом пользователя.

Следующий релиз: сначала Live QA и исправление подтверждённых дефектов; затем 2.4.5 Event Storage integrity/lifecycle по CORE_AUDIT_2_4_4.md. Обновление требует отдельного разрешения владельца VPS.

## Установка и откат

Команды: [SERVERCHEAP_RELEASE.md](SERVERCHEAP_RELEASE.md). Runtime /opt/journal-runtime-2.4.4, приложение /opt/telegram-journal/app от journal. Публичные файлы и baseline проверяются до privileged install, тесты выполняются непривилегированно, backup зашифрован age. [Миграция](MIGRATION_2_4_3_TO_2_4_4.md), [code-only rollback](ROLLBACK_2_4_4.md). Приватные ключи, токены и базы не публикуются.

## Созданные и изменённые файлы (71)

- `README.md`
- `SHA256SUMS`
- `bot_22_experimental.py`
- `dialog_archive.py`
- `docs/ARCHITECTURE.md`
- `docs/CHANGELOG.md`
- `docs/COMMAND_REGISTRY.md`
- `docs/CORE_AUDIT_2_4_4.md`
- `docs/INTELLIGENT_MEMORY.md`
- `docs/LIVE_QA_2_4_4.md`
- `docs/LOAD_TEST_REPORT.md`
- `docs/MIGRATION_2_4_3_TO_2_4_4.md`
- `docs/NLP_ARCHITECTURE.md`
- `docs/NLP_DATASET.md`
- `docs/NLP_EVALUATION.md`
- `docs/PERFORMANCE_REPORT.md`
- `docs/PRIVACY.md`
- `docs/PROJECT_STATUS.md`
- `docs/RELEASE_2_4_4.md`
- `docs/RISKS.md`
- `docs/ROADMAP.md`
- `docs/ROLLBACK_2_4_4.md`
- `docs/SECURITY.md`
- `docs/SERVERCHEAP_RELEASE.md`
- `docs/TASK_LIFECYCLE.md`
- `docs/TELEGRAM_COMMAND_MENU.md`
- `docs/TEST_REPORT.md`
- `journal_accounts.py`
- `journal_classifier.py`
- `journal_commands.py`
- `journal_memory.py`
- `journal_nlp.py`
- `journal_runtime.py`
- `memory_tasks.py`
- `nlp/README.md`
- `nlp/calibration-v1.json`
- `nlp/challenge-evaluation-v1.json`
- `nlp/challenge-initial-v1.json`
- `nlp/context-evaluation-v1.json`
- `nlp/dataset-v1.jsonl`
- `nlp/dialogues-v1.jsonl`
- `nlp/evaluation-v1.json`
- `nlp/intent-v1.json.gz`
- `nlp/load-244.json`
- `nlp/model-v1.sha256`
- `nlp/phase-benchmark-244.json`
- `nlp/runtime-evaluation-v1.json`
- `nlp/task-load-244.json`
- `nlp/temporal-evaluation-v1.json`
- `ops/baseline_2_4_3.sha256`
- `ops/install_candidate.sh`
- `ops/release_files.py`
- `qa/benchmark_memory_244.py`
- `qa/benchmark_task_load_244.py`
- `qa/test_dialog_archive.py`
- `qa/test_intelligent_memory.py`
- `qa/test_release_files.py`
- `qa/verify_upgrade_244.py`
- `requirements-nlp.lock`
- `requirements.lock`
- `requirements.txt`
- `tools/README.md`
- `tools/benchmark_nlp_phases.py`
- `tools/build_context_dataset.py`
- `tools/build_nlp_dataset.py`
- `tools/calibrate_nlp.py`
- `tools/evaluate_challenge.py`
- `tools/evaluate_context.py`
- `tools/evaluate_nlp.py`
- `tools/evaluate_runtime_nlp.py`
- `tools/evaluate_temporal.py`
