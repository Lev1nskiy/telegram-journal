# 2.5.5.2 RC — 16.12.2026

- Story Insights: Политика и отдельное Согласие версии 1.0, реестр согласий в зашифрованном `Vault`, обязательное согласие до QR, пауза старых `watch`-профилей без фиктивного согласия, отзыв через `/stories_off` и внешнее завершение сессии, документы `/privacy` и `/consent` доступны всегда; архивная справка — `/archive_privacy`.
- Новый компактный формат уведомлений Story Insights: «История №N · Просмотр исчез», имя, кликабельный `@username · ID`, локальное время (по умолчанию Europe/Moscow), без технических подробностей; алгоритм двух полных списков и защита от ложных уведомлений сохранены.
- Broadcast Manager: сохранены ручные Custom Emoji, `entities`/`caption_entities`, ссылки, цитаты и код при редактировании, предпросмотре и отправке; ошибка не подменяет черновик.
- UX-аудит текстов и кнопок; формат Journal-уведомлений об изменении/удалении и функциональная логика Reminders не изменялись.
- Документы: [RELEASE_2552](RELEASE_2552.md), [QA_2552](QA_2552.md), [LIVE_QA_2552](LIVE_QA_2552.md), [LEGAL_COMPLIANCE_REPORT](LEGAL_COMPLIANCE_REPORT.md), [UX_COPY_AUDIT](UX_COPY_AUDIT.md), [MIGRATION_REPORT](MIGRATION_REPORT.md), [DEPLOYMENT_GUIDE](DEPLOYMENT_GUIDE.md), [ROLLBACK_GUIDE](ROLLBACK_GUIDE.md). Production не изменён; Live QA и юридическая готовность публичного запуска — `NOT_VERIFIED`/`BLOCKED`.

# 2.4.6 RC — 2026-12-01

- Native detailed/default, inline/compact edit cards, deterministic text/entity diff, deletion-observed timestamps and retained history.
- Saved appearance and one-message task manager with current counters, task lifecycle/priority/category and Search/File navigation.
- Opaque revisioned callbacks, current source authorization at dispatch, multi-dialog queue purge and UI-aware rollback to authentic 2.4.5.1/2.4.5.2.
- Lightweight pinned regex dependency; no ASR/ML model change. Production not deployed; Live QA wait waived by owner; actual clients remain NOT_TESTED.

# 2.4.5.1 RC — 01.12.2026

- Постоянные Memory/Voice без отдельных разрешений и команд включения; старые переключатели не действуют.
- Исправлены lifecycle trigger voice, malformed author, необязательный размер файла, admission старых audio.
- Разделение самостоятельных действий через «и», морфологическая неоднозначность и фильтр регулярных процессов.
- Новый runtime/полный baseline 2.4.5, migration/rollback helpers, resource preflight, health.
- Новые regression/frozen/runtime/installer/migration/age проверки; границы фактической проверки — [QA](QA_2_4_5_1.md).

# 2.4.5.1 RC — Permanent Memory & Voice · 01.12.2026

- Убраны команды согласия и выключения /memory_on, /memory_off, /voice_on, /voice_off, а также /voice_allow и /voice_revoke собеседника. Memory и распознавание обычных голосовых работают постоянно во всех доступных Telegram Business диалогах, включая профили, обновлённые с 2.4.x, без ручного включения.
- Разрешённая область не меняется: обрабатываются только диалоги, к которым владелец разрешил доступ бота в Telegram → Автоматизация чатов; protected/ephemeral/paid не трогаются. Ограничить конкретный чат можно только отзывом доступа в Telegram или /archive_delete ID_чата.
- Registry сокращён с 32 до 29 публичных команд; /voice_status, /memory_mode и весь жизненный цикл задач сохранены. Документация (README, PRIVACY, VOICE_ARCHITECTURE, COMMAND_REGISTRY, SERVERCHEAP, LIVE_QA, ARCHIVE_SEARCH, TASK_LIFECYCLE) приведена к новому контракту; QA-набор обновлён под перманентные функции.

# 2.4.5 RC — Cloud Voice Intelligence & Multimodal Memory · 01.12.2026

- Единый semantic admission для правил, ML, legacy/context и голосовых; исправлены ложные планы/этикет/привычки/третьи лица, неопределённые будущие намерения и морфологическая неоднозначность прошедшего/повелительного.
- Вежливые и вопросительные просьбы, режимы STRICT/BALANCED/EXTENDED, тихие предложения, rate limit только предложений, отдельный feedback об ошибочной классификации.
- Несколько самостоятельных действий, исходные message_id и части, scoped deletion и совместимый rollback cleanup.
- Groq-only async voice lane, encrypted durable jobs, общие атомарные квоты, повторные проверки доступа, отдельные разрешения на внешнюю речь, off-by-default/Free+ZDR review gate, голосовой источник и bounded delayed context.
- 21000 synthetic NLP rows с отдельной тысячей uncertainty, безопасный JSON Stage-A кандидат и честная оценка; он не выбран вместо более точного gate. Русский синтетический Ogg corpus, HTTPX mock tests и opt-in реальный benchmark; реальный Groq ещё NOT RUN.
- Runtime 2.4.5, exact f44c0e8 baseline, additive migration, root-safe install/undo, quota backup support; рабочий VPS не менялся. Детали и результаты: RELEASE_2_4_5.md.

# 2.4.4 RC — Intelligent Memory & Command UX

- Локальная морфология pymorphy3, hybrid rules + checksummed JSON TF-IDF/Logistic intent classifier; синтетический grouped dataset и воспроизводимое обучение/оценка.
- Задачи владельца из просьб собеседника; отказ от присвоения чужих обещаний. Задачи без срока, подтверждение, редактирование/перенос/отмена/выполнение/удаление, источник и owner-checked кнопки.
- Ограниченный контекст, временные фрагменты/интервалы/IANA timezone, безопасная миграция legacy reminders и согласование после отката. Source/queue indexes и legacy privacy cleanup.
- Единый реестр публичных команд, /help и штатное меню Telegram, неблокирующая регистрация и приоритет callback ACK.
- Runtime2.4.4, pinned зависимости, baseline3b3fbfc, QA/нагрузка/документация. Сервер не изменён.

# 2.4.3 RC — Telegram-Native Access Architecture (30.11.2026)

- Автоматический стандартный архив новых доступных диалогов, без обязательного /archive_offer; 30 дней от отправки. Прежние ограничения и сроки сохранены.
- Разделены connection facts, обработка, политика хранения и выдача. Исправлены отсутствие уведомлений при отсутствующей ручной политике и доступ к старым версиям после проверенного reconnect.
- /start и /help актуализированы; /dialogs, /privacy, /archive_delete; legacy aliases сохранены для совместимости, диагностический режим/Probe не расширены.
- Проверка подключения фоновых выдач/скачиваний, отмена queued результатов при отключении, stale GET не перекрывает новый update. Async 2.4.2 сохранён.
- Installer: диагностируемые ошибки, права runtime при umask 077, старые backups не меняются, проверка выбранного baseline/undo, systemd ExecStart/Description, остановка кандидата до recovery. Durable inbox пары 2.4.2/2.4.3 сохраняется.
- 100 тестов, синтетическая миграция настоящего 79b06bd, парная нагрузка 2..100, slow recipient и короткий soak. Живой VPS не обновлён.

# История версий

## 2.4.2 RC · 30.11.2026

- Отдельные durable ingress, обработчики профилей, async HTTPX доставка и bounded exports/files.
- Восстановление подтверждённых событий после crash, backpressure, WAL и privacy TTL транспорта.
- Исправлена временная граница согласия, учтён порядок message_id в одной секунде.
- Root-owned установщик/runtime, непривилегированные тесты, защита пути записи и guard безопасного отката.
- Health/метрики, 82 теста, нагрузка 2–100 профилей, миграция двух настоящих профилей 2.4.1 на синтетических данных.
- Статус RC: требуется живой QA и full root/systemd/age на VPS.

## 2.4.1 RC · 30.11.2026

- Открытая регистрация, отдельные базы и ключи, общий курсор с защитой повторной обработки.
- Поиск по версиям, просмотр файлов, экспорт CSV и Memory с настраиваемой историей.
- Проверка обновления и возврата кода относительно c0485ea, блокировка второго процесса в одном каталоге.
- Зафиксированные зависимости и инструкция для Ubuntu 24.04, Python 3.12.3, ServerCheap.
- 64 теста на Python 3.12.3. Сетевая проверка и прогон systemd на VPS ожидают установки.

## 2.2.3 RC · Stage 01

- Привязка временного кэша и событий доставки к диалогу, отсечение старых непривязанных заданий при миграции.
- Детерминированный срок новых архивных записей от времени отправки.
- Сохраняемая задержка повтора, ограничение попыток, обработка 429 и терминальных отказов.
- Локальная проверка на Python 3.11 и 3.12. Живое развёртывание ожидает согласования.

## Stage 00 · 29.11.2026

- Аудит публичной ветки `main`, коммит `a9cae95`.
- Проверены исходники, контрольные суммы, локальные тесты и ограничения платформы.
- Зафиксированы архитектура, риски и контрольная точка стабилизации.
- Версия приложения не менялась.

## 2.2.2 Experimental

Согласованный архив диалогов, несколько версий, хранение обычных вложений, массивы удалённых ID, экспорт ZIP/JSON и EventInspector. Исходники опубликованы в `main`. Тега релиза и подтверждения работы этой сборки на NKO нет.

## 2.2.1 Experimental

Цитаты для правок и удалений, автор и тег, время отправки, правки и регистрации удаления. Историческая сборка отдельно от текущей ветки.

## 2.1

Историческая установка NKO. Ранее подтверждён запуск, резервная копия исходников использовалась для теста отката.
