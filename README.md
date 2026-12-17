# Telegram Journal · 2.5.7 RC

[Технический отчёт](docs/RELEASE_257_TECHNICAL_REPORT.md) · [Executive Summary](docs/RELEASE_257_EXECUTIVE_SUMMARY.md) · [Память](docs/MEMORY_QUALITY_REPORT.md) · [A/B памяти](docs/MEMORY_AB_COMPARISON.md) · [Поиск](docs/SEARCH_BENCHMARK_REPORT.md) · [Голос](docs/VOICE_QA_REPORT.md) · [Архив](docs/ARCHIVE_RELIABILITY_REPORT.md) · [PR №27](docs/PR27_INTEGRATION_REPORT.md) · [Безопасность](docs/SECURITY_REGRESSION_REPORT.md) · [Производительность](docs/PERFORMANCE_REPORT.md) · [Установка](docs/DEPLOYMENT_PLAN.md) · [Live QA](docs/LIVE_QA_PLAN.md) · [Действия владельца](docs/OWNER_ACTIONS.md) · [Откат](docs/ROLLBACK_REPORT.md) · [Объявление](docs/USER_ANNOUNCEMENT.md) · [SBOM](docs/SBOM_257.cdx.json)

**2.5.7 RC — Intelligence & Reliability Update** от baseline `2.5.6.2 RC`
(`0774083d7dea492fcc6c256dae2855ca7dc066a4`). Ветка: `opencode/2.5.7`;
production не изменялся; `owner_approval=PENDING`, `deployment=NOT_DEPLOYED`.

- **Intelligent Memory 2.0:** композиционный intent-veto `memory_intent_v2.py`
  (оптатив/пожелания/цитаты/гипотезы/пересказ/эмоции/вопросы/сарказм/чужие
  поручения) и ограниченный rescue-путь `memory_typo.py`; «Дай бог» больше не
  создаёт задачу, реальные поручения с матом/вежливостью сохраняются. Holdout
  1200: Precision 1.000000, Recall 0.977737, FPR 0.000000, mandatory 32/32;
  baseline 2.5.6.2: Precision 0.954111, Recall 0.925788, FPR 0.036309.
- **Контекст/исполнители/сроки/мультизадачи:** отмена «Хотя не надо, я уже
  купила», «Сходи за хлебом», различение OWNER/COUNTERPART/THIRD_PARTY/JOINT,
  «к пяти»/«до шести»/«после обеда»/«полвторого»/«полтретьего»/«без
  пятнадцати восемь»; 4 старых ожидания `unknown` обновлены по требованию 2.5.7.
- **Обратная связь «Это не задача»:** удаление из активных, отмена
  доставок/напоминаний, защита от восстановления, зашифрованный `body_key` в
  `jm_feedback` в пределах owner/chat/cid; без plaintext и глобального обучения;
  legacy-кандидаты «Дай бог» только в диагностике `cleanup_candidates`.
- **Archive Reliability + PR №27:** `dialog_archive.py`, `journal_access.py`,
  `journal_accounts.py` — consent boundary `since_cid/since_message_id`,
  `connection_status`, `status_state`, `ja_dialog_skips`/`ja_limit_state`,
  атомарный cursor/transaction; Phase I/II security сохранены.
- **Deep Search 2.0:** `search_intent.py` (разговорные запросы, частичное
  морфологическое/fuzzy-совпадение) + локальная MIT-модель E5; 340 запросов:
  Recall@5 1.000000, Precision@5 0.200000, MRR 0.970833, nDCG@5 0.978419,
  p95 +1.02% к baseline. Честное ограничение: correct_empty_rate 45% на
  40 no-answer запросах (см. `docs/DEEP_SEARCH_REPORT.md`).
- **Voice:** архитектура 2.5.6.1/2.5.6.2 сохранена; 200 синтетических OGG и
  эталонных расшифровок: Precision 1.000000, Recall 1.000000, parity 200/200
  (baseline Precision 0.937107/Recall 0.993333/FPR 0.2); реальный Groq ASR,
  WER/CER и acoustic Live QA — `NOT_VERIFIED`.
- **Безопасность/производительность:** Security Gate 2.0 fast/release/deep
  расширен `qa/security_gate_257.py` для NLP/поиска/embeddings/feedback/контекста/
  voice/архива; 1683 прежних + новые security-тесты. 5..25 профилей локально
  PASS (RAM/CPU/p95 в пределах +10%), 500/1000 — Linux CI на точном SHA
  (artifact `rc257-performance`); soak 120 c PASS (RSS growth 6.168 MiB, max queue
  11). Полные Linux-результаты и artifact IDs — в `dist/2.5.7/evidence.json`.
- **Релиз/ops:** `ops/install_257.sh` (backup+verify до остановки службы,
  `migrate_257.py` ×2, health/recovery/SQLite/Vault/queues/smoke, auto-rollback,
  `INSTALLED_PENDING_LIVE_QA`, `installed.json` не перезаписывается),
  `ops/observe_257.sh` для 24-часового read-only наблюдения, workflows
  `rc257.yml` и `security-gate-257.yml`, комплект `dist/2.5.7/` и 30 отчётов.
- **Ограничения:** реальный Groq ASR Live QA, production Live QA, 24 часа
  наблюдения, production root/systemd hardening и Workspace sync — `NOT_VERIFIED`
  до действий владельца; установка выполняется владельцем одной SSH-командой
  после отдельного разрешения. См. [RESIDUAL_RISKS.md](docs/RESIDUAL_RISKS.md).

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
