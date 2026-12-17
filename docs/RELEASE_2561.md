# Telegram Journal 2.5.6.1 RC — Voice Recovery & Task Consistency Hotfix

Дата подготовки: 2026-12-17. Ветка: `opencode/2.5.6.1`.
Production baseline: `2.5.6 RC`, commit
`3c16574977740fe870be5c12ec802b8aec743c02`, фактический production manifest
`ffe15f59c102b8452e1493fabbd11dab273bdce809b0a52d1ebf9604c87df905`.
Production на момент подготовки комплекта **не изменялся**; hotfix не
устанавливался; `DEPLOYMENT_VERIFIED` для 2.5.6.1 не создавался; массовые
объявления не отправлялись.

## 1. Состав hotfix

1. **Voice Recovery**:
   - `voice_availability.py` — единый Voice Availability Manager, явные
     состояния, публичные Free limits, объяснения и действия для оператора;
     событийная attestation policy v2 без календарного TTL: `verified_at`
     остаётся датой подтверждения владельца, `CURRENT_ATTESTATION_POLICY=2`,
     `attestation_scope()` — SHA-256-отпечаток provider/model/language/policy/
     Free caps; изменение существенных настроек требует нового подтверждения;
   - `voice_asr.py` — классификация ошибок Groq, bounded retry/backoff +
     `Retry-After`, `VoiceCircuitBreaker`, эффективные лимиты
     `10/100/1800/7200` с зажимом старых значений `voice.env`, минимальное
     биллинговое окно 10 c, reject галлюцинаций/служебного текста, метрики
     `vq_metrics`/`vq_meta` без секретов, `GroqASRProvider.list_models()`
     (официальный `GET /openai/v1/models`) и захват rate-limit заголовков;
   - `voice_runtime.py` — персистентные счётчики, latency p50/p95/p99,
     rate/quota/auth/model latches, fail-closed latch
     `PROVIDER_CONDITIONS_REVIEW_REQUIRED` при наблюдаемом RPD-лимите выше
     Free cap, событийные дедуплицированные уведомления только primary owner
     (без плановых 7д/3д/24ч TTL-напоминаний), half-open recovery;
   - `voice_memory.py` — счётчики принятых/отклонённых, понятный
     `/voice_status` без календарного срока, исправление гонки lease в
     `complete()` и commit в `cancel()`, сохранение `asr_provider`;
   - `journal_runtime.py`, `control_plane.py` — `subsystem_status`/
     `degraded_subsystems`, диагностика Voice в `/runtime_status`, безопасные
     оператор-уведомления без влияния на Health/Recovery Gate;
   - `ops/voice_attestation.py` — штатная идемпотентная процедура `status`/
     `confirm` с явными подтверждениями Free tier, ZDR и отсутствия payment
     method; пишет `VOICE_FREE_TIER_VERIFIED_AT`, `VOICE_ZDR_VERIFIED`,
     `VOICE_ATTESTATION_POLICY=2`, `VOICE_ATTESTATION_SCOPE`; ключ не
     печатается и не изменяется, запись 0600 и sidecar
     `voice-attestation.json`; `--ttl-days` отклоняется;
   - `ops/voice_real_qa.py` — owner-run реальная проверка Groq через
     `GET /openai/v1/models` и один синтетический OGG; только обезличенные
     агрегаты, ключ не печатается;
   - `docs/ATTESTATION_AUDIT_2561.md` — исторический аудит семидневного TTL:
     внутреннее решение 2.4.5 RC, не требование Groq/закона; пересмотрено на
     событийную модель без календарного таймера.
2. **Task Manager State Consistency**:
   - `memory_tasks.py` — единый источник `is_active_status()`/`active_tasks()`;
     на него переведены `/tasks`, `/reminders`, массовые действия, помощник
     очистки, напоминания, утренняя сводка и проекция `memory_pending`;
   - `journal_ui.py` — bulk/cleanup показывают только активные задачи, пустые
     состояния понятны, устаревшие callback-кнопки отвечают «Эта задача больше
     не активна.» и не меняют состояние, ошибка транзакции очистки не
     показывается как успех;
   - `ops/migrate_2561.py` — аддитивная идемпотентная миграция 2.5.6 +
     `reconcile_task_state()` для уже затронутых аккаунтов без повторной очистки
     и без удаления пользовательских задач.
3. **Совместимость и ops**:
   - `bot_22_experimental.py`: `VERSION = "2.5.6.1 RC"`, `/version` динамический;
   - `ops/deployment_receipt_2511.py`: поддержка `2.5.6.1 RC` и runtime
     `/opt/journal-runtime-2.5.6.1/bin/python`;
   - `ops/prepare_rollback_2511.py`: baseline допускает `2.5.6 RC`/`2.5.6.1 RC`;
   - `ops/release_files.py`: проверка обязательного состава 2.5.6.1;
   - `ops/voice.env.example`: новые Free limits, policy/scope и процедура
     attestation без календарного TTL;
   - `release_notes.json` и `docs/ANNOUNCEMENT_2561.md`: пользовательский
     анонс без технического жаргона, включая отмену еженедельного
     подтверждения.
4. **Документация**: `ATTESTATION_AUDIT_2561.md`, `VOICE_ROOT_CAUSE_2561.md`,
   `VOICE_ARCHITECTURE_2561.md`, `VOICE_PROVIDER_POLICY_2561.md`,
   `VOICE_REAL_PROVIDER_QA_2561.md`, `VOICE_RECOVERY_GUIDE.md`,
   `RELEASE_2561.md`, `QA_2561.md`, `LIVE_QA_2561.md`,
   `ANNOUNCEMENT_2561.md`; обновлены README, CHANGELOG, COMMAND_REGISTRY,
   DEPLOYMENT_GUIDE, ROLLBACK_GUIDE, AGENTS и постоянные требования
   автосборки/анонсов.
5. **QA**: 629 новых тестов в 7 модулях: Attestation lifecycle 37, Voice
   availability 34 (31 unit + 3 integration), Provider errors 70, Queue
   recovery 48, Deduplication 35, Restart/recovery 32, Voice/Text parity 100,
   Reminders integration 100, Account isolation 34, Privacy/security 41,
   Operator notifications 32, Runtime resilience 40, TMSC-00..25 = 26.
   `TMSC_00` воспроизводит production-дефект: FAIL на `3c16574`, PASS после
   исправления.

## 2. Пользовательский анонс (кратко)

«Голосовые сообщения снова распознаются, а поручения из них попадают в задачи
так же, как текстовые. Подтверждение условий Groq больше не нужно обновлять
каждую неделю: бот попросит проверить условия только при изменении настроек
или правил. Очищенные задачи больше не появляются в разделе массовых действий
и в помощнике очистки. Основные функции Journal продолжают работать, даже если
голосовые временно недоступны». Полный текст —
[ANNOUNCEMENT_2561.md](ANNOUNCEMENT_2561.md).

## 3. Проверки и статусы

- **Portable Windows regression** (только `PORTABLE_FUNCTIONAL`, не Linux
  proof) — фиксируется в `QA_2561.md` и отчёте комплекта на точном чистом SHA.
- **Linux CI** (`regression`, `memory`, `lifecycle`) — workflow
  `.github/workflows/rc2561.yml` и `qa/linux_release_256.py` обновлены под
  baseline `2.5.6 RC` → `2.5.6.1 RC`, `ops/migrate_2561.py`,
  `deployment_smoke` 36/36 и signed test receipt; фактический запуск на Linux
  фиксируется отдельно (`NOT_VERIFIED`, пока CI не завершён на точном SHA).
- **Manifest/kit** — `tools/release_manifest.py verify --archive --root .`,
  `source.zip` (ZIP comment = commit), `SHA256SUMS`, `verify_kit.py` — статус
  фиксируется в `dist/2.5.6.1/evidence.json`; непроверенное не объявляется PASS.
- **Реальный Groq ASR 2.5.6.1** — выполняется owner-run скриптом развёртывания
  (`ops/voice_real_qa.py`) после подтверждения условий Groq и attestation;
  до выполнения — `NOT_VERIFIED`.
- **Live QA владельцем** — `NOT_VERIFIED`; чек-лист
  [LIVE_QA_2561.md](LIVE_QA_2561.md).
- **Production** — `2.5.6 RC` (`3c16574`) остаётся без изменений до отдельного
  разрешения владельца на точный SHA 2.5.6.1 и выполнения контролируемой
  установки с backup/rollback. Статус production до Live QA:
  `INSTALLED_PENDING_LIVE_QA` (для 2.5.6 RC, `installed.json` baseline
  `2.5.5.2 RC` не перезаписывается). `DEPLOYMENT_VERIFIED` для 2.5.6.1 не
  создаётся до Live QA и отдельного решения владельца.

## 4. Ограничения

- Голосовые работают при подтверждении условий Free tier и ZDR Groq; повторное
  подтверждение требуется только при изменении настроек, политики/лимитов или
  по событию изменения условий провайдера. Календарного недельного TTL больше
  нет.
- Внешний LLM и платные сервисы не подключены. Массовые объявления не
  отправляются.
- Локальный offline Whisper не реализован (см.
  [VOICE_PROVIDER_POLICY_2561.md](VOICE_PROVIDER_POLICY_2561.md)).
- Юридические вопросы публичного запуска Story Insights остаются открытыми.
- Linux lifecycle/CI и реальный провайдер требуют отдельных подтверждённых
  запусков; до них соответствующие пункты имеют статус `NOT_VERIFIED`.

## 5. Следующие шаги

1. Закоммитить изменения в `opencode/2.5.6.1`, опубликовать ветку и получить
   зелёные Linux CI (`regression`, `memory`, `lifecycle`) на точном SHA.
2. Собрать `dist/2.5.6.1` и проверить `verify_kit.py`/`SHA256SUMS`.
3. Получить разрешение владельца на точный финальный SHA и выполнить
   контролируемую установку с backup, attestation, `migrate_2561.py`,
   synthetic Groq QA, проверкой TMSC и Health/Recovery; статус —
   `INSTALLED_PENDING_LIVE_QA`.
4. Передать владельцу короткий чек-лист Live QA V01–V08 + TMSC.
