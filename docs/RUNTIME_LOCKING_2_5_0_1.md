# Контракт runtime 2.5.0.1

## Блокировки и исполнители

Один профиль — один невложенный ProfileLock. Внутри разрешены короткие SQLite-транзакции своего профиля; запрещены HTTP, блокировка другого профиля, ASR, ONNX, ожидание другого runtime.work. Повторный захват Task даёт LOCK_REENTRY, вложенный work из потока — NESTED_PROFILE_WORK. Асинхронная функция вместо синхронной операции отвергается.

Profile lock ожидание: 8 с; executor work: 15 с; handler: 30 с; shutdown runtime: 20 с; systemd TimeoutStopSec: 30 с. Конфигурационные handler/work/shutdown budgets ограничены 120 с, исходные health thresholds не изменены. GET подключения имеет отдельную HTTP-полосу и бюджет 8 с; отправка — 30 с, polling — 35 с, загрузка файла — 36 с. Ограничение gate удерживается до завершения настоящего потока, даже при отмене await.

Интерактивный Deep Search также разделён: профильная транзакция откатывается при запросе вычисления, затем полный поиск/ONNX исполняется на отдельном соединении с PRAGMA query_only=ON в export executor без profile lock. Финальная короткая транзакция повторно проверяет запрос/ревизию и источники; delivery ещё раз проверяет доступ и digest. Повреждённый индекс в read-only query не ремонтируется; это делает штатный writer.

## Durable ingress

PENDING → PROCESSING → удаление только после успешного профильного commit/маркерa. Ошибка даёт RETRY, продолжающаяся запись — UNKNOWN; после трёх ошибок или окончательного отказа — TERMINAL. TERMINAL сохраняет payload и блокирует только голову собственной lane до решения оператора или исходного expiry. FIFO и original expires сохраняются. При старте нового процесса PROCESSING/UNKNOWN переводятся в RETRY: поток прежнего процесса уже завершён вместе с ним. Чтения Telegram и административные операции используют прежние revision/digest и новые маркеры частичного выполнения.

Ручной повтор TERMINAL требует остановленной службы, копии базы и проверки причины. Нельзя удалять jr_inbox, сбрасывать cursor, менять expires или массово сбрасывать attempts. Автоматический обход повреждённой головы не реализован. Обнаружение систематического TERMINAL означает NO-GO до устранения причины.

## Неопределённая доставка и shutdown

Перед сетевой отправкой durable jr_sends=SENDING. Таймаут/сетевой неопределённый ответ либо отмена после claim дают UNKNOWN. После crash SENDING старого run также становится UNKNOWN; оригинальный outbox сохраняется. Повтор допускается только отдельным решением оператора после проверки, поскольку Telegram мог принять первый запрос. API_ACCEPTED не означает прочтение. Broadcast сохраняет собственный аналогичный ledger.

При завершении останавливаются producers, ограниченно дренируются и отменяются задачи, ожидаются реальные futures, затем на собственных потоках закрываются SQLite и клиенты. Если неуправляемый поток/C++ не завершился за бюджет, сохраняется SHUTDOWN_TIMEOUT и выполняется контролируемый exit 70. Нормальный путь не использует принудительное завершение. Внешний SIGKILL остаётся аварийным сценарием с durable recovery; устойчивость данных проверяется отдельно.

## Health V2

Legacy format=1/healthy сохранены; health_version=2 добавляет HEALTHY/DEGRADED/UNHEALTHY/STARTING/RECOVERING. Старые условия heartbeat<10 с, inbox пуст либо oldest<120 с, expired_ingress=0 не ослаблены. Есть независимые агрегаты progress, handler duration, blocked lanes, executor age, lock wait/hold, outbox progress, API, Voice/Broadcast/Search и shutdown. В диагностике нет owner IDs, chat IDs или payload.

Причины: INGRESS_STALLED, INGRESS_RETENTION_EXCEEDED, HANDLER_TIMEOUT, LOCK_WAIT_EXCEEDED, EXECUTOR_SATURATED, EXTERNAL_API_UNAVAILABLE, OUTBOX_STALLED, BACKGROUND_WORKER_FAILED, SHUTDOWN_TIMEOUT; дополнительно INGRESS_TERMINAL и OUTBOX_UNKNOWN_DELIVERY. Операторская проверка сохраняет exit codes 0/1/2 и выводит только фиксированные reason codes. Старый файл/heartbeat остаётся неисправностью.
