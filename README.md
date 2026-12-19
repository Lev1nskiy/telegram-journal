# Telegram Journal 2.5.8.1 RC

Управление в личном чате, интерактивные объявления и статистика раскрытий. Начните с /start. Для настройки рассылок назначенные администраторы используют /broadcast.

[Состав](docs/RELEASE_NOTES_258.md) · [Интеграция](docs/INTEGRATION_REPORT_258.md) · [Навигация](docs/UI_INVENTORY_258.md) · [Рассылки](docs/BROADCAST_258.md) · [Проверки](docs/QA_REPORT_258.md) · [Установка](docs/DEPLOYMENT_258.md) · [Откат](docs/ROLLBACK_258.md) · [Допуск](docs/RELEASE_READINESS_258.md)

## История предыдущих выпусков

# Telegram Journal · 2.5.7.1 RC

[Технический отчёт](docs/RELEASE_2571_TECHNICAL_REPORT.md) · [Executive Summary](docs/RELEASE_2571_EXECUTIVE_SUMMARY.md) · [Первопричина поиска](docs/SEARCH_ROOT_CAUSE_REPORT.md) · [Архитектура поиска](docs/SEARCH_ARCHITECTURE_REPORT.md) · [Корпус](docs/SEARCH_CORPUS_REPORT.md) · [Качество поиска](docs/SEARCH_QUALITY_REPORT.md) · [No-answer](docs/SEARCH_NO_ANSWER_REPORT.md) · [A/B/C](docs/SEARCH_AB_TEST_REPORT.md) · [Ablation](docs/SEARCH_ABLATION_REPORT.md) · [Память](docs/MEMORY_REGRESSION_REPORT.md) · [12 FN](docs/MEMORY_FALSE_NEGATIVE_REPORT.md) · [Голос reference](docs/VOICE_REFERENCE_QA_REPORT.md) · [Реальный ASR](docs/VOICE_REAL_ASR_REPORT.md) · [Архив](docs/ARCHIVE_REGRESSION_REPORT.md) · [Безопасность](docs/SECURITY_REGRESSION_REPORT.md) · [Security Gate](docs/SECURITY_GATE_REPORT.md) · [Производительность](docs/PERFORMANCE_REPORT.md) · [Soak](docs/SOAK_REPORT.md) · [Установка](docs/DEPLOYMENT_REPORT.md) · [Live QA](docs/LIVE_QA_PLAN.md) · [Наблюдение](docs/OBSERVATION_PLAN.md) · [Действия владельца](docs/OWNER_ACTIONS.md) · [Откат](docs/ROLLBACK_REPORT.md) · [Объявление](docs/USER_ANNOUNCEMENT.md) · [SBOM](docs/SBOM_2571.cdx.json)

**2.5.7.1 RC — Search Intelligence & Reliability Hotfix** поверх рабочей версии `2.5.7 RC` (`a805021fcb98281419248769ed8a89caee4761cc`) и production baseline `2.5.6.2 RC` (`0774083d7dea492fcc6c256dae2855ca7dc066a4`). Ветка: `opencode/2.5.7.1`; статус: `READY_TO_DEPLOY` (техническая готовность), `owner_approval=PENDING`, `deployment=NOT_DEPLOYED`; production не изменялся.

- **Первопричина и исправление:** E5 cosine 0.825 пропускал семантически похожие, но нерелевантные сообщения, а `select` не проверял релевантность и заполнял Top-K. Добавлен локальный адаптивный `search_relevance_gate.py` (hard-veto по кодам/числам/датам/отрицаниям + калиброванная гибридная оценка, порог 0.55, dev→calibration без holdout-подгонки), bounded top-24 semantic-only; пустая выдача — валидный результат с понятным сообщением UI. `search_relevance_v3.py`/`search_providers.py` сохраняют exact/access/owner/scope инварианты.
- **Новый замороженный корпус:** 2200 уникальных синтетических запросов (dev 600, calibration 600, holdout 1000: 680 answerable + 320 no-answer), 441 сообщение; holdout SHA `9bb48706…`; A/B/C + ablation на реальном encrypted fixture и локальной E5.
- **Метрики holdout (2.5.7.1):** Correct Empty Rate 100%, False Result Rate 0%, Hit Rate@5 100%, Recall@5 100%, Returned Result Precision 100%, MRR 100%, nDCG@5 100%; детали и latency — в `docs/SEARCH_QUALITY_REPORT.md`/`SEARCH_PERFORMANCE_REPORT.md` (финальные числа и CI artifact IDs — в `dist/2.5.7.1/evidence.json` точного SHA).
- **Память:** сохранены результаты 2.5.7: holdout 1200 Precision 1.0, Recall 0.977737, FPR 0.0, mandatory 32/32; 12 FN проанализированы без подгонки правил (`MEMORY_FALSE_NEGATIVE_REPORT.md`).
- **Голос:** reference pipeline 200 синтетических OGG Precision 1.0/Recall 1.0/parity 200/200; реальный Groq ASR/WER/CER/acoustic — `NOT_VERIFIED` (внешний блокер).
- **Архив:** Archive QA 63/63 PASS; новые сценарии согласованности архива и поискового индекса (удаление/редактирование/отзыв доступа/повреждённые embeddings) — PASS.
- **Безопасность:** 1683 прежних сценария + 16 тестов 2.5.7 сохранены; добавлены 197 сценариев 2.5.7.1 в 8 категориях; Security Gate fast/release/deep PASS; Bandit High=0, triage сохранён; SBOM `docs/SBOM_2571.cdx.json`.
- **Производительность/zero-cost:** синтетические профили 5..1000 и soak 120 c в CI; бюджеты RAM/CPU/p95/p99 ≤+10% относительно 2.5.7 RC; дополнительные расходы 0 ₽; новых runtime-зависимостей нет.
- **Релиз/ops:** `ops/install_2571.sh` поддерживает оба пути `2.5.6.2→2.5.7.1` и `2.5.7→2.5.7.1` (определение фактического manifest, backup+verify до остановки службы, migrate_2571 ×2, auto-rollback к фактическому baseline, `installed.json` не перезаписывается); `ops/observe_2571.sh` для 24h read-only наблюдения; workflows `rc2571.yml` и `security-gate-2571.yml`; комплект `dist/2.5.7.1/` и 36 отчётов/SBOM.
- **Ограничения:** real ASR, production Live QA, 24h observation, production root/systemd hardening, Workspace (Google Drive) — `NOT_VERIFIED`; установка выполняется владельцем одной SSH-командой после отдельного разрешения. См. `docs/RESIDUAL_RISKS_REPORT.md`.

## Предыдущая версия 2.5.6.2 RC


[Phase II Executive Summary](docs/SECURITY_PHASE2_EXECUTIVE_SUMMARY.md) · [Audit Report](docs/SECURITY_PHASE2_AUDIT_REPORT.md) · [Findings](docs/SECURITY_PHASE2_FINDINGS.json) · [QA](docs/SECURITY_PHASE2_QA_REPORT.md) · [План установки](docs/SECURITY_PHASE2_DEPLOYMENT_PLAN.md) · [Откат](docs/SECURITY_PHASE2_ROLLBACK_PLAN.md) · [Действия владельца](docs/SECURITY_PHASE2_OWNER_ACTIONS.md) · [Live QA](docs/SECURITY_PHASE2_LIVE_QA.md) · [Пользовательское объявление](docs/SECURITY_PHASE2_USER_ANNOUNCEMENT.md) · [Остаточные риски](docs/SECURITY_PHASE2_RESIDUAL_RISKS.md) · [SBOM](docs/SBOM_2562.cdx.json)

**2.5.6.2 RC — Security & Reliability Update (Phase II)** поверх production
baseline `2.5.6.1 RC` (`aaeae82b03f7459d23830505e24dd7257c3af161`) и Phase I
`d06218ba018ec793213e1df9821548c60222b0e4`. Ветка:
`opencode/security-hardening-phase2`; PR остаётся Draft, production не
изменялся, merge/deploy — только владелец.

- Phase II аудит нашёл и исправил 10 новых проблем (1 High, 5 Medium, 4 Low):
  redacted/protected direct control мог фатально остановить runtime; смешанный
  Telegram update давал неоднозначный owner/lane; remote LLM получил
  connection-time DNS public check + pinned backend + bounded streaming +
  строгий UDS path; Voice breaker больше не застревает в `HALF_OPEN`;
  broadcast admin видит/меняет только свои кампании; `clear_all_tasks`
  очищает все активные задачи профиля в `BEGIN IMMEDIATE`; sync Telegram
  использует hardened opener без ambient proxy/redirect и с лимитом ответа;
  policy v2 env scope fail-closed; Security Gate отклоняет dependency options;
  edge-case guard'ы. Всего в реестре 18 FIXED, 2 FALSE_POSITIVE, 5
  `NOT_VERIFIED` (внешние/инфраструктурные/Live QA).
- 1622 новых Phase II security-сценария (14 категорий) + 61 Phase I = 1683;
  Security Gate 2.0 (`fast`/`release`/`deep`), Bandit triage 133/133 (0 High,
  0 подтверждённых), `pip-audit` без известных уязвимостей, SBOM CycloneDX 1.5
  (47 компонентов), flaky30 и performance 5..1000 workflows.
- Автоматизированный `ops/install_2562.sh install`: проверка manifest,
  backup+verify до остановки службы, идемпотентная `migrate_2562.py` ×2,
  health/recovery/SQLite/Vault/queues/smoke, auto-rollback, статус
  `INSTALLED_PENDING_LIVE_QA` (не перезаписывает `installed.json` и не создаёт
  `DEPLOYMENT_VERIFIED`). Одна команда владельцу — в
  [SECURITY_PHASE2_OWNER_ACTIONS.md](docs/SECURITY_PHASE2_OWNER_ACTIONS.md) и
  [SECURITY_PHASE2_DEPLOYMENT_PLAN.md](docs/SECURITY_PHASE2_DEPLOYMENT_PLAN.md).
- Статусы: production остаётся на `2.5.6.1 RC` (`INSTALLED_PENDING_LIVE_QA`);
  `installed.json` не перезаписывался, `DEPLOYMENT_VERIFIED` не создавался,
  массовые объявления не отправлялись. Windows portable regression —
  3083/3083 PASS (только `PORTABLE_FUNCTIONAL`); финальные Linux CI статусы и
  артефакты на точном SHA — в `evidence.json` релизного комплекта. Live QA,
  Groq ZDR/Free, root-права и systemd hardening drop-in (`MemoryHigh=1024M`,
  `MemoryMax=1536M`) — `NOT_VERIFIED` до действий владельца.

## Предыдущая версия 2.5.6.1 RC

[Релиз 2.5.6.1](docs/RELEASE_2561.md) · [Пользовательское объявление](docs/ANNOUNCEMENT_2561.md) · [Восстановление голосовых](docs/VOICE_RECOVERY_GUIDE.md) · [Ручная установка](docs/DEPLOYMENT_GUIDE.md) · [Откат](docs/ROLLBACK_GUIDE.md) · [QA](docs/QA_2561.md) · [Live QA](docs/LIVE_QA_2561.md) · [Юридический отчёт](docs/LEGAL_COMPLIANCE_REPORT.md) · [Story Insights](docs/STORY_INSIGHTS.md) · [Security-аудит](docs/SECURITY_AUDIT_REPORT.md)

**2.5.6.1 RC — Voice Recovery & Task Consistency Hotfix** поверх production
baseline 2.5.6 RC (3c16574977740fe870be5c12ec802b8aec743c02).
Ветка: opencode/2.5.6.1.

- Голосовые сообщения снова распознаются: единый Voice Availability Manager
  (voice_availability.py), понятные состояния и объяснения, штатная
  operator-attestation (ops/voice_attestation.py), событийная политика v2
  без календарного TTL (повторное подтверждение только при смене настроек/
  политики или условий провайдера; docs/ATTESTATION_AUDIT_2561.md),
  событийные уведомления только primary owner, классификация ошибок Groq,
  bounded retry/backoff, circuit breaker, квоты с эффективными Free limits
  10/100/1800/7200 и зажимом старых значений voice.env
  (18/1800/6480/25920), ops/voice_real_qa.py. Privacy-гейты и ZDR не
  ослаблены; успешный ASR не доказывает ZDR/Free Plan.
- Деградация Voice больше не скрыта: /voice_status, subsystem_status.voice
  и degraded_subsystems в /runtime_status/Health; основные функции Journal
  (текст, архив, задачи, напоминания) продолжают работать.
- Task Manager State Consistency: единый источник активных задач
  (is_active_status()/active_tasks()) для /tasks, /reminders, массовых
  действий, помощника очистки, напоминаний, сводки и memory_pending;
  очищенные задачи больше не отображаются в массовых действиях; старые кнопки
  отвечают «Эта задача больше не активна.»; ops/migrate_2561.py исправляет
  уже затронутые аккаунты без повторной очистки и удаления задач.
- 629 новых синтетических тестов (включая обязательные группы Voice Recovery
  и TMSC-00..25); TMSC_00 воспроизводит production-дефект: FAIL на 3c16574,
  PASS после исправления.
- Статусы: production остаётся на 2.5.6 RC (3c16574,
  INSTALLED_PENDING_LIVE_QA, installed.json baseline 2.5.5.2 RC не
  перезаписывается) до отдельного разрешения владельца на точный SHA 2.5.6.1.
  DEPLOYMENT_VERIFIED для 2.5.6.1 не создавался, массовые объявления не
  отправлялись. Реальный Groq ASR 2.5.6.1 и Live QA владельцем —
  NOT_VERIFIED. Linux CI/lifecycle и финальные отчёты фиксируются в
  dist/2.5.6.1/; Windows portable — только PORTABLE_FUNCTIONAL.
- Ограничения: голосовые работают при действующем подтверждении условий
  бесплатного тарифа и ZDR Groq; внешний LLM и платные сервисы отключены;
  локальный offline Whisper не реализован (оценка — в
  [VOICE_PROVIDER_POLICY_2561.md](docs/VOICE_PROVIDER_POLICY_2561.md)).

[Предыдущая версия 2.5.6 RC](docs/RELEASE_256.md) · [Предыдущая версия 2.5.5.2 RC](docs/RELEASE_2552.md) · [Простой процесс](docs/SIMPLE_RELEASE_PROCESS.md) · [Изменения](CHANGELOG.md) · [Безопасность](SECURITY.md) · [Данные](PRIVACY.md)

## История прежних версий

## Предыдущая версия 2.5.2 RC

Telegram Journal хранит доступные сообщения, изменения и вложения из Telegram Business. Он помогает искать записи, выделять задачи из текста и голосовых и экспортировать архив. Выбор собеседника доступен по имени и @тегу.

[Возможности релиза](docs/RELEASE_2_5_2.md) · [Справочник](docs/CONTACT_DIRECTORY.md) · [Интерфейс](docs/IOS_DESIGN_SYSTEM.md) · [QA](docs/QA_2_5_2.md) · [Допуск](docs/DEPLOYMENT_READINESS_2_5_2.md) · [Ручная установка](docs/DEPLOYMENT_2_5_2.md) · [Откат](docs/ROLLBACK_2_5_2.md).

Для самостоятельной установки используется Ubuntu 24.04 и Python 3.12. Служба предназначена для небольшого VPS. Ориентир текущей ресурсной проверки составляет 2 vCPU и около 3,8 ГиБ RAM. Сервер хранит ключи и данные профиля в защищённых каталогах. Фактический Telegram UI и публичность проверяются отдельно.

[Участие](CONTRIBUTING.md) · [Безопасность](SECURITY.md) · [Обработка данных](PRIVACY.md) · [Изменения](CHANGELOG.md) · [План развития](docs/ROADMAP.md).

## Предыдущая версия

Порядок выпуска 2.5.1.1 RC описан в [локальном процессе](docs/SIMPLE_RELEASE_PROCESS.md) и [инструкции ручного деплоя](docs/LOCAL_DEPLOYMENT.md).

# Telegram Journal 2.5.1.1 RC

Memory распознаёт договорённость о совместном действии. Гибридный поиск учитывает тематические признаки, смысл и явную связь ответов. Изменения выпускаются в приватной ветке. [Draft PR №20](https://github.com/Lev1nskiy/telegram-journal/pull/20)

[Релиз](docs/RELEASE_2_5_1_1.md) · [Пользователю](docs/USER_GUIDE_2_5_1_1.md) · [QA](docs/QA_2_5_1_1.md) · [Допуск](docs/DEPLOYMENT_READINESS_2_5_1_1.md) · [Установка](docs/DEPLOYMENT_2_5_1_1.md) · [Статус установки](docs/DEPLOYMENT_DIAGNOSTICS.md) · [Откат](docs/ROLLBACK_2_5_1_1.md).

Локальные продуктовые пороги пройдены. Production-статус определяется после проверки фактически установленной версии, журнала сервиса, бэкапа и пользовательских сценариев. Экспериментальные LLM и cross-encoder остаются выключены.

<details><summary>История прежних версий и исходные справочные материалы</summary>

# Telegram Journal 2.5.0.3 RC

Аварийная стабилизация runtime. [Релиз](docs/RELEASE_2_5_0_3.md), [QA](docs/QA_2_5_0_3.md), [допуск](docs/DEPLOYMENT_READINESS_2_5_0_3.md), [инцидент 2.5.0.2](docs/INCIDENT_ROOT_CAUSE_2_5_0_2.md), [ручная установка](docs/DEPLOYMENT_2_5_0_3.md), [откат](docs/ROLLBACK_2_5_0_3.md).

До завершения CI статус NOT VERIFIED. Production и merge автоматически не выполняются.

# P0: 2.5.0.2 — восстановление ingress и deployment gate

Текущий кандидат release/servercheap-2.5.0.2. Production recovery не подтверждено; следующие продукты приостановлены. Подробности: [аварийный отчёт](docs/EMERGENCY_2_5_0_2.md). Ниже сохранена история прежних кандидатов.

# Telegram Journal 2.5.0.1 RC — аварийное исправление

**P0: production по аварийному ТЗ владельца — неисправная 2.4.8 после отката с установленной 2.5.0.** Подготовлена `release/servercheap-2.5.0.1`, [Draft PR #16](https://github.com/Lev1nskiy/telegram-journal/pull/16). Исправлен воспроизведённый deadlock, подготовлены bounded runtime, durable recovery, Health V2, dual-baseline offline installer и независимые аварийные уведомления. [Релиз](docs/RELEASE_2_5_0_1.md), [RCA](docs/INCIDENT_2_5_0_1.md), [QA](docs/QA_2_5_0_1.md), [готовность](docs/DEPLOYMENT_READINESS_2_5_0_1.md), [установка/откат](docs/SERVERCHEAP_2_5_0_1.md). Merge и production deployment не выполнялись; дальнейшие продуктовые этапы приостановлены.

## Сохранённая история 2.5.0

Telegram Journal сохраняет обычные сообщения, версии и разрешённые вложения из доступных боту диалогов Telegram, сообщает о правках и зарегистрированных удалениях, помогает искать записи и автоматически выделять задачи из текста и голосовых.

Текущая ветка: `release/servercheap-2.5.0`, [Draft PR15](https://github.com/Lev1nskiy/telegram-journal/pull/15) в исправленную 2.4.8 `495ae861b228b8e67467dfb6037b2fac3e10bc11`. Реализованы локальный semantic/hybrid/exact search, encrypted persistent index, bounded background jobs, native UI/filters и Intelligence Core контракты. [Использование](docs/DEEP_SEARCH_V2.md), [релиз](docs/RELEASE_2_5_0.md), [QA](docs/QA_2_5_0.md), [модели](docs/EMBEDDING_MODEL_RESEARCH.md), [ресурсы](docs/SEARCH_BENCHMARK.md), [готовность](docs/DEPLOYMENT_READINESS_2_5_0.md), [установка](docs/SERVERCHEAP_2_5_0.md). Итоговый автоматический статус проверяется по точному head PR; merge/production deployment не выполнялись.

Ниже сохранена история закрытого этапа2.4.8. Основа — подлинная 2.4.7 RC, `c4a34628a839649c887a87fa1be4ea1797fe0125`. По подтверждению владельца в ТЗ 2.4.8 эта версия установлена на VPS.

**2.4.8 RC опубликована в [Draft PR #14](https://github.com/Lev1nskiy/telegram-journal/pull/14); автоматические проверки релиза пройдены.** Реализованы Broadcast Manager V2, аудитория старых профилей без повторного `/start`, панель, pause/resume, контролируемый повтор и объявления после подписанного подтверждения установки. Для `5515378` подтверждены 377/377 тестов кандидата, 311/311 основы, manifest, 17 namespace-сценариев, Linux mock-циклы до 10 000 и настоящий systemd: установка, объявление, откат, повторное обновление, age restore. [Доказательства и границы](docs/QA_2_4_8.md). Production и реальные получатели не менялись; установка требует отдельного поручения владельца.

[Состав 2.4.8](docs/RELEASE_2_4_8.md) · [QA](docs/QA_2_4_8.md) · [Аудит](docs/AUDIT_2_4_8.md) · [Рассылки V2](docs/BROADCAST_MANAGER_V2.md) · [Аудитория V2](docs/AUDIENCE_RESOLUTION_V2.md) · [Автообъявления](docs/AUTOMATIC_ANNOUNCEMENTS.md) · [Готовность](docs/DEPLOYMENT_READINESS_2_4_8.md) · [Установка/откат](docs/SERVERCHEAP_2_4_8.md) · [Roadmap](docs/ROADMAP.md)

## Предыдущая основа 2.4.7

Ниже сохранена история функциональности и первоначальных проверок 2.4.7. Финальный c4a3462 прошёл [push CI](https://github.com/Lev1nskiy/telegram-journal/actions/runs/46760461079) и [PR CI](https://github.com/Lev1nskiy/telegram-journal/actions/runs/46760474267); его рабочая установка позднее подтверждена владельцем в ТЗ 2.4.8. Это не подтверждает проверки нового кода.

- В уведомлениях о редактировании снова отдельно показаны полные версии «Было» и «Стало». Посимвольные отметки и счётчик изменений убраны; история, сворачивание и страницы сохранены.
- Добавлен общий разбор разговорного времени: «полтретьего дня», «без десяти пять вечера», «через полтора часа» и другие проверенные конструкции.
- Исправлены проверенные случаи объединения связанных действий и общей даты для группы поручений. Уточнение срока сохраняет прежний идентификатор задачи и обновляет расписание.
- Поиск учитывает ошибочную раскладку, случайные пробелы и дополнительные опечатки; доступен точный режим.
- Добавлена отдельная устойчивая очередь рассылок для явно назначенных администраторов: черновик, предпросмотр, подтверждение, планирование, отмена и статистика.
- Перед новой загрузкой медиа учитываются общий бюджет, свободное пространство и уже выполняющиеся загрузки. Сохранённые данные ради квоты не удаляются.

После исправления целостности релиза повторно пройдены **288/288 тестов baseline и 311/311 текущей версии** на Ubuntu 24.04/Python 3.12.16. [Linux CI для `a840ce7`](https://github.com/Lev1nskiy/telegram-journal/actions/runs/46758964274) также подтвердил манифест из чистого checkout и `git archive`, три внутренние суммы NLP-моделей, подлинный baseline, пять регрессий генератора, upgrade/rollback/reupgrade, **16/16 сценариев установщика** в rootless namespace Ubuntu 22.04 и настоящее тестовое восстановление age. [Сводка и исходные отчёты](docs/qa-247/hotfix-ci-summary.json). Последующие изменения документации требуют собственной проверки манифеста в CI. На одинаковом наборе из 28 синтетических сценариев исходная версия прошла 20, текущая — 28; ASR подставлен. Реальный systemd, рабочий бэкап и установка на VPS не проверялись.

**Коммит `0f9ceee` использовать для установки нельзя:** его четыре записи SHA256SUMS были рассчитаны по CRLF вместо опубликованных LF. Исправленная сборка считает raw Git blobs; проверки целостности установщика сохранены. Порядок воспроизведения приведён в [руководстве по манифесту](docs/RELEASE_MANIFEST_2_4_7.md).

## Основные команды

| Команда | Назначение |
|---|---|
| `/start` | Начать работу и получить описание обработки данных |
| `/help` | Открыть справку |
| `/version` | Узнать установленную версию |
| `/dialogs` | Посмотреть обнаруженные доступные диалоги |
| `/tasks` | Открыть список задач и действия с ними |
| `/tasks_clear` | Очистить все активные задачи (с подтверждением) |
| `/reminders` | Посмотреть запланированные напоминания |
| `/settings` | Настройки профиля и уведомлений проекта |
| `/search запрос` | Поиск по доступному архиву |
| `/search --exact фраза` | Точный поиск |
| `/search --semantic фраза` | Локальный поиск по смыслу |
| `/search_status` | Состояние индекса и подтверждаемый rebuild |
| `/files` | Каталог сохранённых файлов |
| `/archive_export ID_чата` | Экспорт архива в ZIP |
| `/archive_export_csv ID_чата` | Экспорт в CSV |
| `/voice_status` | Состояние распознавания голосовых |
| `/archive_delete ID_чата` | Удалить сохранённое и прекратить обработку указанного чата |

Административные команды рассылок описаны в [отдельном руководстве](docs/BROADCAST_MANAGER_V1.md). По умолчанию администраторы рассылок не назначены.

## Memory и голосовые

Memory и Voice работают автоматически в доступных диалогах. Отдельные команды включения модулей не нужны. Доступ к чатам настраивается в Telegram → Автоматизация чатов; прежние явные запреты и сроки хранения сохранены. Новые архивы по умолчанию хранятся 30 дней.

Поручения проходят единый Reminders Engine 2.0: структурную проверку намерения, исполнителя `OWNER/COUNTERPART/JOINT/THIRD_PARTY/UNKNOWN`, конкретного действия, времени и контекста. Цитаты, неопределённость, бытовые реплики, немедленные просьбы и сообщения о других людях не превращаются в задачи; сомнительные кандидаты тихие и видны только в `/tasks`. Пользовательские режимы `strict/balanced/extended` и `/memory_mode` удалены — поведение единообразно для всех профилей. Сложная произвольная речь не объявляется полностью распознанной; внешний LLM по умолчанию выключен и требует явного согласия.

Для обычных голосовых используется Groq, `whisper-large-v3-turbo`, `language=ru`. Передаются аудиобайты без истории переписки и Telegram ID. Нужны настроенный `GROQ_API_KEY`, проверенные условия бесплатного аккаунта и сохранённые технические проверки провайдера. Защищённые и одноразовые вложения не обрабатываются. Платного запасного провайдера нет.

## Проверка исходников

На Linux с Python 3.12:

```bash
sha256sum --quiet -c SHA256SUMS
python3.12 tools/release_manifest.py verify --tree HEAD --root . --archive
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock
.venv/bin/python -m unittest discover -s qa -v
```

Рабочий запуск не требует sklearn, локального Whisper, PyTorch, TTS или FFmpeg. Исследовательские зависимости перечислены отдельно в `requirements-nlp.lock`, зависимости синтетических аудиоматериалов — в `requirements-audio-fixtures.lock`. В тестах используются собственные синтетические записи, а не реальные личные сообщения.

## Что ещё не завершено

Локальный semantic/hybrid search и signed automatic announcements реализованы в кандидате; их фактический QA и ограничения описаны выше. Цели Recall@5≥0.85 и дополнительного idle≤350MiB не достигнуты. Внутренний текст PDF/DOCX/OCR, полная интеграция отдельной Event Storage ветки и потоковый экспорт остаются будущими этапами. Реальные Groq ASR, клиенты Telegram, восстановление рабочего бэкапа и длительные проверки этой версии не подтверждены.

Предыдущие версии: [2.4.6](docs/RELEASE_2_4_6.md), [2.4.5.2](docs/RELEASE_2_4_5_2.md), [2.4.5.1](docs/RELEASE_2_4_5_1.md). Их исторические результаты не считаются проверкой 2.4.7.

</details>
