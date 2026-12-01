# 2.4.6 presentation boundary

Exact grapheme-aware `journal_diff` → pure `journal_renderer.Card` → encrypted `JournalUI` session/controller → existing durable outbox/async transport. The existing archive owns versions; Memory owns tasks/scheduler; NativeAccess/retention remain authorities. New tables `ju_sessions` and `ju_delivery` contain hashed metadata links only. Archive payloads gain whitelisted entities without replacing SQL schemas or rotating keys. Empty entity lists do not change old revision fingerprints. ArchiveSearch gains an optional presentation sink/session key; ranking/download/storage algorithms remain shared. [Detailed design](NOTIFICATION_UI_2.md).

# Архитектурные изменения 2.4.5.2

Общий Semantic Eligibility Gate перед классификацией/контекстной мутацией; morphology finite-predicate Multitask → per-action Temporal → existing encrypted Task Lifecycle. Owner legacy context bypass запрещён для составных источников. Search ranking использует bounded encrypted snapshot, без plaintext индекса. Один polling/per-account workers/HTTPX/WAL/inbox/outbox сохраняются. [Подробности](MULTITASK_V3_2_4_5_2.md), [модель](NLP_V3_MODEL_CARD.md). Отдельных разрешений Memory/Voice не добавлено.

Ниже — историческое описание.

# Изменения архитектуры 2.4.5.1 RC

Memory и Voice автоматически входят в жизненный цикл каждого профиля; отдельных module permits нет. NativeAccess/владелец/соединение и блокировка всего диалога сохраняют границы данных. Voice admission ограничен новой временной границей, текущие durable jobs сохраняются. [Аудит и взаимодействие](REFACTOR_AUDIT_2_4_5_1.md), [миграция](MIGRATION_2_4_5_TO_2_4_5_1.md). Конкурентное ядро, формат inbox и outbox не заменены.

Ниже — историческое описание предыдущей архитектуры; актуальные продуктовые изменения определены документами 2.4.5.1.

> Дополнение 2.4.5 RC: [Memory Precision](MEMORY_PRECISION_2_4_5.md), [Voice architecture](VOICE_ARCHITECTURE_2_4_5.md), [release report](RELEASE_2_4_5.md). Ниже — сохранённая базовая архитектура 2.4.4. Локальный текстовый NLP не использует облако; обычная речь передаётся Groq только после отдельных разрешений и Free/ZDR pre-flight.

# Архитектура 2.4.4 RC

Единственный `getUpdates` → зашифрованный durable inbox и cursor → маршрутизация подключения/профиля → NativeAccess → per-account worker → Journal/Memory → scoped encrypted outbox → Async HTTPX. WAL, bounded pools, сетевые retries/backpressure, фоновые экспорты, recovery и health сохранены из 2.4.3.

CPU-работа Memory выполняется внутри существующего ограниченного executor, SQLite принадлежит рабочему потоку. Морфологический анализатор, ограниченный кэш отдельных слов и модель общие на процесс, не на пользователя. Команды других профилей не ждут сеть под чужим owner lock. Модель и словарь загружаются лениво; холодная обработка отдельно измерена.

`journal_nlp.py`: нормализация, морфология, намерение/исполнитель, интервалы времени. `journal_classifier.py`: проверенный ограниченный JSON, локальный TF-IDF/Logistic inference без обучающих зависимостей. `memory_tasks.py`: зашифрованный Task Lifecycle, источники, кнопки, legacy projection и scheduler. `journal_memory.py`: прежний точный парсер и ограниченный resolver с темой сохранены для совместимости; классификация исполнителя применяется только к кандидатам, а не ко всем 5000 репликам.

`jm_tasks` — материализованное состояние задачи, а не второй журнал переписки. `jm_sources` связывает HMAC сообщений и задач; `jm_delivery` отменяет ещё не отправленные уведомления; `jm_privacy` обеспечивает очистку при старом `/memory_off` даже после отката к 2.4.3. `jm_meta` хранит маркер миграции и checkpoint совместимой проекции. Текст/источник/срок/владелец в payload зашифрованы; scope/identity — HMAC, active/deadline — технические метаданные.

`journal_commands.py` связывает меню, help, синтаксис и фактическую диспетчеризацию. Регистрация меню — отдельная ограниченная background-задача; ошибки Telegram не останавливают polling. Callback проходит private sender + bot origin + owner + task ID + revision + текущую политику. Callback ACK имеет приоритет перед обычными уведомлениями, чтобы не зависеть от длинной очереди.

Archive/Search/Media/Export не переписаны. [Результаты аудита и дальнейшие сервисные границы](CORE_AUDIT_2_4_4.md). Mini App и HTTP API в этом релизе отсутствуют.
