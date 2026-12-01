# Immediate stage completed: 2.4.6 UI

Following 2.4.5.2 automatic QA, work moved directly to the approved Notification UI 2.0/Task Manager V1 scope without waiting for Live QA. This does not authorize deployment. Subsequent Event Storage, Media optimization and stabilization remain future work, with Mini App deferred. See current [release](RELEASE_2_4_6.md); earlier planning below is historical.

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
