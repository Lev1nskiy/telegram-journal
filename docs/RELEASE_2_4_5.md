> Исторический документ 2.4.5. Для текущей 2.4.5.1 используйте [релиз](RELEASE_2_4_5_1.md), [установку](SERVERCHEAP_2_4_5_1.md) и [Live QA](LIVE_QA_2_4_5_1.md). Старые команды обновления не применяются к новому кандидату.

# Telegram Journal 2.4.5 RC — Cloud Voice Intelligence & Multimodal Memory

База `release/servercheap-2.4.4`, **f44c0e8dcf81a42925dff6a8d8a60084db692fd7**. Ветка `release/servercheap-2.4.5`, PR направляется в 2.4.4, не автоматически в main. Итоговый опубликованный SHA сообщается отдельно после сравнения Git tree с проверенной сборкой, чтобы не создавать самоссылочный checksum. VPS не изменён.

## Реализовано

- Memory Precision: единый semantic gate для rules/ML/legacy/context/voice, признаки реального действия/исполнителя, third-party/uncertainty/привычки/пожелания/морфологическая неоднозначность. Все семь пользовательских negative-классов воспроизведены; их приватные оригиналы не публикуются.
- Вежливые/будущие вопросы, разные регистры Memory, составные русские числительные и явные часы/минуты. Неполное двусоставное время запрашивает уточнение, не молча округляется.
- STRICT по умолчанию, BALANCED/EXTENDED с отдельным admission; существующие задачи сохраняются. Предложения без push в STRICT, cap 20 и rate limits в других режимах; реальные due notifications не ограничиваются этим фильтром. Явный feedback ошибочной классификации, без online training.
- Несколько самостоятельных частей, original source ID + internal part, source cleanup/rollback anchors; сроки не переносятся всем действиям. Источник/кнопки/Task Lifecycle и один scheduler сохранены.
- Groq-only async voice lane: Ogg/Opus напрямую, ru/transcriptions/verbose_json, модель Turbo; no history prompt/translation/fallback. Off by default. Keyless startup, отдельные разрешения внешней передачи, repeated NativeAccess checks, encrypted profile jobs, lease/retries/expiry/revocation, org-wide persistent quota/cooldown/global slots, quality gate и bounded multimodal replay.
- Voice status/Health отдельно от основного Journal, исходное время/автор/длительность/provider/model у задач. Обычная речь без задач не создаёт отдельный transcript push. Полная транскрипция после обработки по умолчанию не хранится.
- Registry 32 публичных команд: прежние 28 + memory_mode/voice_status/voice_on/voice_off. Русское меню, /help и проверка callback ownership сохранены. (В 2.4.5.1 voice_on/voice_off и memory_on/off удалены — см. CHANGELOG 2.4.5.1.)
- Dataset V2 21000 synthetic rows (включая 1000 uncertainty), Stage-A safe JSON кандидат и воспроизводимое исследование. Кандидат хуже по validation и не включён для свободного admission. 18 synthetic Ogg-файлов, mock tests, opt-in real benchmark.
- Runtime `/opt/journal-runtime-2.4.5`, pinned прежние лёгкие runtime-зависимости, root-safe installer, exact baseline, age backup с quota DB, additive migration и контролируемый undo. Локальных ASR/тяжёлых сервисов нет.

## Проверено и не проверено

**199 PASS / 0 FAIL / 0 SKIP**, 24.620 с; baseline 138/138. Два исходных encrypted профиля, ключи/owners/tasks/reminders/archive/queues/cursor/inbox сохраняются; old-code read/return и SQLite integrity PASS. Тесты реального Runtime с контролируемой сетью покрывают конкуренцию Voice/команд/текста/due/export, два voice-профиля и 429/auth failure.

Финальная regression нагрузка: 1000/5000/10000 сообщений, 5 профилей; ожидаемые 10/50/100 задач, ноль FP notices/missing/false-terminal на этих данных. После неё добавлены и проверены unit/temporal cases составных числительных; source provenance и ограничения нагрузочного замера раскрыты отдельно. NLP auto P/R/F1 на synthetic test 1.0, предложение precision 1.0; это уже development/regression после hardening, не независимая живая точность. Исходные неудачные результаты сохранены.

**Реальный Groq NOT RUN.** Free tier/ZDR конкретной организации не проверены, API key отсутствует. Russian WER/CER, качество обеих ASR моделей, фактические network latency и реальная бесплатность аккаунта не подтверждены. Voice остаётся выключенным до отдельной настройки. Только локальная квота не гарантирует нулевую цену; приложение не включает оплату и требует operator Free/ZDR review, действующий семь дней.

Full privileged install/systemd/age decrypt-restore на ServerCheap, живой Telegram/меню устройств/долгая эксплуатация и расширенный Search/ZIP/CSV/media QA не выполнялись. RC готов к проверке кода/контролируемому Live QA; облачные критерии приёмки полностью не закрыты. QA/security review выполнен той же моделью, не внешним аудитором.

## Ограничения и долг

Factored 21000 строк не равно 21000 независимых натуральных разговоров; нужен отдельный замороженный корпус. Не решены вся риторика/сарказм/сложная coreference, вся пунктуация, многословные даты и arbitrary corrections. Multi-action split поддерживает только консервативные самостоятельные части; обычное «и» не всегда разделяет задачи. Очень длинные/неоднозначные ASR предложения не обрезаются до выдуманного поручения. Quality thresholds эвристические; пропущенное отрицание и уверенная ASR-галлюцинация не гарантированно обнаруживаются.

Только обычный Telegram voice P0; аудиодокументы/видео/кружочки пока не подключены. HTTP Bot API не даёт мгновенной проверки индивидуального Business recipients исключения; уже переданный HTTPS-запрос невозможно отозвать. Повторный ASR после crash может расходовать квоту повторно, но не дублирует задачу; внешнее exactly-once не доказано. Общая дисковая квота приложения, долгий RAM plateau и полноценный Event/Media lifecycle рефакторинг остаются отдельным этапом.

Для отката обязателен prepare_rollback_245: отменяет незавершённые cloud jobs, сохраняет задачи/ключи и включает совместимую очистку multipart-source старым кодом. Просто переключить ExecStart без подготовки нельзя. После полного data-restore локальный quota snapshot может отставать от организации; до сверки/истечения окна Voice выключен.

## Установка и следующий этап

[ServerCheap + private API key + rollback](SERVERCHEAP_2_4_5.md), [Groq pre-flight и официальные ссылки](GROQ_PREFLIGHT_2_4_5.md), [QA/NLP/ASR](QA_EVALUATION_2_4_5.md), [производительность](PERFORMANCE_2_4_5.md), [архитектура](VOICE_ARCHITECTURE_2_4_5.md), [Memory Precision](MEMORY_PRECISION_2_4_5.md), [живой QA](LIVE_QA_2_4_5.md). Не обновлять VPS без отдельного подтверждения.

Следующий этап — реальная проверка Free/ZDR и русского ASR, независимый по данным anti-spam QA, затем 2.4.6 Event Storage integrity/lifecycle. Mini App/API не реализованы. Список файлов ниже фиксирует только публичный код/синтетические данные; токены, ключи, SQLite и личная переписка не публикуются.

## Изменённые и созданные файлы

- `README.md`
- `SHA256SUMS`
- `bot_22_experimental.py`
- `dialog_archive.py`
- `docs/ARCHITECTURE.md`
- `docs/CHANGELOG.md`
- `docs/COMMAND_REGISTRY.md`
- `docs/GROQ_PREFLIGHT_2_4_5.md`
- `docs/INTELLIGENT_MEMORY.md`
- `docs/LIVE_QA_2_4_5.md`
- `docs/MEMORY_PRECISION_2_4_5.md`
- `docs/NLP_ARCHITECTURE.md`
- `docs/PERFORMANCE_2_4_5.md`
- `docs/PRIVACY.md`
- `docs/PROJECT_STATUS.md`
- `docs/QA_EVALUATION_2_4_5.md`
- `docs/RELEASE_2_4_5.md`
- `docs/ROADMAP.md`
- `docs/SECURITY.md`
- `docs/SERVERCHEAP_2_4_5.md`
- `docs/TELEGRAM_COMMAND_MENU.md`
- `docs/VOICE_ARCHITECTURE_2_4_5.md`
- `journal_commands.py`
- `journal_nlp.py`
- `journal_runtime.py`
- `memory_eligibility.py`
- `memory_multitask.py`
- `memory_tasks.py`
- `nlp/v2/README.md`
- `nlp/v2/comparison-2.4.4.json`
- `nlp/v2/comparison-2.4.5.json`
- `nlp/v2/comparison-before-runtime-hardening.json`
- `nlp/v2/comparison.json`
- `nlp/v2/dataset-report.json`
- `nlp/v2/dataset-v2.jsonl`
- `nlp/v2/eligibility-v2.json.gz`
- `nlp/v2/evaluation-before-runtime-hardening.json`
- `nlp/v2/evaluation.json`
- `nlp/v2/model.sha256`
- `nlp/v2/runtime-baseline-final.json`
- `nlp/v2/runtime-hardening-initial.json`
- `nlp/v2/runtime-validation-before-predicate-fix.json`
- `nlp/v2/runtime-validation.json`
- `nlp/v2/voice-emulator-benchmark.json`
- `nlp/voice/README.md`
- `nlp/voice/cancel.ogg`
- `nlp/voice/conversation.ogg`
- `nlp/voice/correction.ogg`
- `nlp/voice/delegation.ogg`
- `nlp/voice/future_question.ogg`
- `nlp/voice/instruction.ogg`
- `nlp/voice/joint.ogg`
- `nlp/voice/manifest.json`
- `nlp/voice/multi.ogg`
- `nlp/voice/negation.ogg`
- `nlp/voice/noise.ogg`
- `nlp/voice/number.ogg`
- `nlp/voice/owner_promise.ogg`
- `nlp/voice/peer_promise.ogg`
- `nlp/voice/polite.ogg`
- `nlp/voice/silence.ogg`
- `nlp/voice/slang.ogg`
- `nlp/voice/technical.ogg`
- `nlp/voice/wish.ogg`
- `ops/backup_application.py`
- `ops/baseline_2_4_4.sha256`
- `ops/install_candidate.sh`
- `ops/prepare_rollback_245.py`
- `ops/release_files.py`
- `ops/voice.env.example`
- `qa/fixtures/voice/README.md`
- `qa/fixtures/voice/silence.ogg`
- `qa/test_application_backup.py`
- `qa/test_dialog_archive.py`
- `qa/test_intelligent_memory.py`
- `qa/test_memory_precision.py`
- `qa/test_release_files.py`
- `qa/test_voice_intelligence.py`
- `qa/verify_upgrade_245.py`
- `requirements-audio-fixtures.lock`
- `requirements.lock`
- `requirements.txt`
- `tools/benchmark_cloud_asr.py`
- `tools/benchmark_voice_245.py`
- `tools/build_memory_v2.py`
- `tools/build_voice_corpus.py`
- `tools/compare_memory_245.py`
- `tools/evaluate_memory_pipeline_245.py`
- `tools/train_memory_v2.py`
- `voice_asr.py`
- `voice_memory.py`
- `voice_runtime.py`
