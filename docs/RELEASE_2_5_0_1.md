# Telegram Journal 2.5.0.1 RC — аварийное исправление

Ветка `release/servercheap-2.5.0.1`, [Draft PR #16](https://github.com/Lev1nskiy/telegram-journal/pull/16) в `release/servercheap-2.5.0`; основа cf62d2a9de3f991c96009547a4741a3045543be4. Публикация обычным push, без merge/auto-merge/force push. Production агентом не менялась.

Исправлен воспроизведённый deadlock административного refresh аудитории. Добавлены короткие locks, ограниченные handler/executor/HTTP/shutdown budgets, защита от незавершённых потоков и повторной записи после отмены, durable состояния ingress, контроль истечения срока, дедупликация частичных admin-операций и сохранение неопределённой доставки без автоматического повтора. Broadcast получает время процессора при непрерывном ingress. Health V2 объясняет причину отказа, сохраняя строгие старые критерии.

Подготовлены dual-baseline installer с подлинных 2.4.8 и 2.5.0, offline backup остановленной службы, отдельный root runtime и подписанное подтверждение установки. Перед rollback проверяются UNKNOWN delivery и частичная административная операция: при небезопасном откате сохраняется кандидат и остановленная служба.

Независимый emergency notifier использует только разрешённые личные каналы и категорию service, читает профили без записи, имеет отдельный root ledger и требует явного подтверждения оператора. Ни одного реального уведомления при разработке не отправлено.

Deep Search V2, Archive, Memory, Voice, Tasks, Broadcast V2, UI и signed deployment protocol сохранены. Это RC: готовность определяется результатами точного SHA, ограничениями [QA](QA_2_5_0_1.md) и [readiness](DEPLOYMENT_READINESS_2_5_0_1.md). Дальнейшие продуктовые версии приостановлены до стабилизации.

[Инцидент/RCA](INCIDENT_2_5_0_1.md), [контракт runtime](RUNTIME_LOCKING_2_5_0_1.md), [установка/откат](SERVERCHEAP_2_5_0_1.md), [аварийные уведомления](EMERGENCY_NOTIFY.md).
