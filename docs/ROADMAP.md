# Текущий этап 2.5.2 RC

2.5.2 RC включает справочник, управление задачами, контекст Memory и поиск. Кастомные эмодзи и экспериментальный ASR перенесены в 2.5.2.1. Отдельные условия аудита определяют готовность к публичному выпуску и ручной установке. [Текущий релиз](RELEASE_2_5_2.md)

| Версия | Направление |
| --- | --- |
| 2.5.3 | Deep Search V3 и Context Intelligence |
| 2.5.4 | Smart Follow-up |
| 2.5.5 | Adaptive Context Learning |
| 2.5.6 | Deep Search Answer Mode |
| 2.6.0 | Document Intelligence |
| Позднее | Group Agent, Download Manager и Telegram Shield |
| Финал | Mini App |

## Предыдущий этап 2.5.1.1 RC

Memory V4 и тематический Deep Search прошли локальные продуктовые проверки. Следующий шаг для этого кандидата включает сверку действующего baseline, ручное обновление VPS, проверку копии и сценариев Telegram. Local LLM Research V2 остаётся экспериментом с выбором модели вне текущего выпуска. Утренняя сводка V1 и Search UI V2 входят в 2.5.1.1 RC. Этапы 2.5.2–2.5.5 начинаются по отдельному поручению.

Подробности: [допуск](DEPLOYMENT_READINESS_2_5_1_1.md), [языковая модель](MEMORY_CONTEXT_INTELLIGENCE_V4.md), [данные](DATASET_AUDIT_2511.md), [LLM](LOCAL_LLM_RESEARCH_V2.md).

## Предыдущая дорожная карта

# P0: 2.5.0.2 — восстановление ingress и deployment gate

Текущий кандидат release/servercheap-2.5.0.2. Production recovery не подтверждено; следующие продукты приостановлены. Подробности: [аварийный отчёт](EMERGENCY_2_5_0_2.md). Ниже сохранена история прежних кандидатов.

# Приоритет P0: аварийная стабилизация 2.5.0.1

По актуальному ТЗ владельца production неисправна на 2.4.8 после отката с установленной 2.5.0. Ранее указанные версии production ниже — история. Текущая работа: release/servercheap-2.5.0.1, Draft PR #16. Сначала устранение runtime deadlock, восстановление ingress, bounded shutdown, health, оба install/recovery пути и достоверный QA. Подробности: [релиз](RELEASE_2_5_0_1.md), [готовность](DEPLOYMENT_READINESS_2_5_0_1.md). Дальнейшие 2.5.1–3.0 приостановлены до стабилизации и отдельного поручения; весь согласованный roadmap ниже сохранён. Самостоятельный merge/deployment запрещён.

## История и согласованная последовательность

# Согласованный roadmap — текущая 2.5.0

Текущий этап — 2.5.0 RC Deep Search V2 после закрытия P0 и публикации исправленной 2.4.8 (495ae86). Production 2.4.7 c4a3462 подтверждена владельцем, новым кодом не заменена. Порядок согласованных версий сохраняется; следующие этапы — только по отдельному заданию.

| Версия | Направление |
|---|---|
| 2.4.8 | Broadcast/Audience V2, автоматические объявления, надёжность — опубликована, исправлена и автоматически проверена |
| 2.5.0 | Deep Search V2 — текущий RC, см. QA_2_5_0.md |
| 2.5.1 | Smart Follow-up |
| 2.5.2 | Document Intelligence |
| 2.5.3 | Smart Digest |
| 2.5.4 | Voice Intelligence V2 |
| 2.6.0 | Smart File Manager |
| 2.6.1 | Telegram Shield |
| 2.6.2 | Mobile Export V2 |
| 2.6.3 | Smart Collections |
| 2.7.0 | Personal Finance |
| 2.7.1 | Storage Assistant |
| 2.7.2 | Calendar Sync |
| 2.7.3 | Focus Mode — только уведомления Journal |
| 2.7.4 | Connection Monitor |
| 2.8.0 | Group Agent — отдельное пространство и роли; требования обсудить отдельно |
| 3.0.0 | Mini App — последний этап |

## Архитектурные границы P1

В 2.4.8 эти интерфейсы документируются, без параллельных серверов/ledger и тяжёлых зависимостей.

| Контракт | Поля и инварианты |
|---|---|
| Structured Event | event_id, type, owner/scope, source, observed_at, version; идемпотентность и привязка источника; text/voice/edit/delete сохраняют проверку доступа |
| Background Job | job_id, type, owner/scope, source_event, state, due, attempts, lease; ограниченная очередь, отмена при утрате доступа, ограниченные повторы |
| Notification Policy | owner, category, preference, recipient_channel, delivery_state; политика отдельно от технического исхода, настройки пользователя имеют приоритет |
| Search Provider | query + owner/scope + filters + cursor → результаты с source_id/version и проверкой доступа; FTS работает без будущего semantic backend |
| Group Space | group_id, отдельные membership/roles и group-scoped storage; роли группы не открывают личный архив участника |

Deployment Event имеет отдельный подписанный источник; произвольный Structured Event не создаёт объявления. Будущий Group Agent не получает личные базы/ключи/архивы через подстановку ID. Focus Mode не управляет другими приложениями или всеми уведомлениями Telegram. Семантический поиск, Group Agent и Mini App в 2.4.8 не реализуются.

## Исторический roadmap до 2.4.7

Следующие планы и номера сохранены для истории; они заменены таблицей выше.

# Завершённый прежний этап: интерфейс 2.4.6

После автоматического QA 2.4.5.2 работа перешла к утверждённым Notification UI 2.0 и Task Manager V1 без ожидания Live QA. Это не давало разрешения на deployment. [Исторический релиз](RELEASE_2_4_6.md).

# Текущее направление: 2.4.5.2 RC

Завершить новый blind NLP/ordinary-chat QA, расширить object/goal/multitask holdout и живой Search/Voice/recovery QA; закрыть readiness до production GO. Затем 2.4.6 Event Storage по отдельному заданию; Media/Core stabilization/API/Mini App остаются будущими этапами. [Ограничения](KNOWN_LIMITATIONS_2_4_5_2.md).

Ниже — исторический roadmap.

# Текущее направление: 2.4.5.1 Stability Update

Завершить контролируемый Live QA Memory/Voice, Ubuntu/systemd update/rollback и реальную Groq-транскрибацию; затем длительные soak и отложенные Search/Export/Media сценарии. Код 2.4.6 не включён в этот кандидат, HTTP Backend/Mini App не реализуются. [Допуск](DEPLOYMENT_READINESS_2_4_5_1.md).

Исторический roadmap:

# Roadmap после 2.4.5

| Версия | Направление | Статус |
|---|---|---|
| 2.4.5 RC | Memory Precision, uncertainty, облачный Voice и мультимодальный контекст | кандидат; реальный Free/ZDR/ASR QA требуется отдельно |
| 2.4.6 | развитие существующего Event Storage, integrity/diff/idempotency/lifecycle | план, новый параллельный ledger не нужен без доказательства |
| 2.4.7 | Media abstraction, дисковые квоты, временные файлы/экспорты | план, без необоснованного S3/MinIO |
| 2.4.8 | длительная стабилизация Journal/Search/Export/Memory/Voice и recovery | план, сначала закрыть живой QA |
| 2.5.0 | сервисные интерфейсы/FastAPI Backend | после стабилизации, не часть 2.4.5 |
| 2.6.0 | Mini App | отложена |

Приоритет следующего шага — независимый по данным QA обычной переписки и реального русского ASR в пределах проверенного Free аккаунта; уменьшать подтверждённые ошибки, не искусственно раздувать датасет вариациями. Никаких обещаний реализовать все версии в текущей задаче или автоматически обновить VPS.
