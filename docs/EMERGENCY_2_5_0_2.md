# 2.5.0.2 RC — аварийное восстановление ingress

Production по отчёту владельца 02.12.2026: неисправная 2.4.8; 2.5.0.1 была отклонена health gate и автоматически откачена. Конкретный production API method/status остаётся NOT VERIFIED. Предположение 400/403/404 не является доказанным кодом ошибки.

## Дефекты и исправление

2.5.0.1 оставляла TERMINAL в голове lane и считала любой такой случай глобальной неисправностью. Новый Recovery сохраняет исходные payload/TTL до проверяемого завершения, account/admin markers и raw executor fencing. Успешное применение, безопасный отказ маршрута, явный отзыв и expiry имеют разные ограниченные технические outcome records; payload в бессрочный quarantine не переносится. Schema repair использует LEFT JOIN-совместимый протокол: дополняет отсутствующие metadata, согласует expires с оригиналом, отмечает orphan metadata без исполнения отсутствующего события. Повторная миграция идемпотентна.

Состояния PENDING→PROCESSING→RESOLVED; временная ошибка→RETRY; неизвестный эффект→UNKNOWN; нерешённая ошибка→TERMINAL. UNKNOWN/TERMINAL не пропускаются универсально. Старый EXTERNAL_API_UNAVAILABLE безопасно повторно проверяется только для транзакционных account events с idempotency markers, без partial admin effects. Производный маршрут удаляется перед повторным GET, никаких разрешений/архивов это не удаляет. Partial admin/unknown external effects остаются fenced. Безопасно отвергнутый GET до локальных эффектов закрывает только это событие; следующие события снова проходят access/route validation.

Классификация учитывает method/status/category: getBusinessConnection 400/403/404 — CONNECTION_UNAVAILABLE, не универсальный revoke; 401 — AUTHENTICATION_FAILED; getUpdates409 — POLLING_CONFLICT; 429 — RATE_LIMITED с retry_after; GET5xx/timeout/network/malformed — безопасный RETRY; send timeout/5xx — DELIVERY_UNKNOWN без автоматического повтора. Callback acknowledgement не отменяет завершённую административную операцию; authentication failure остаётся fatal. В диагностике нет token/raw response/chat/connection IDs.

## Health и установка

Health V3 различает фактический historical progress, число уникальных blocked lanes, resolver outcomes и executor/database canary. RECOVERING требует подтверждённого продвижения; одного heartbeat недостаточно. DEGRADED для unresolved lane допускается только при доказанном независимом прогрессе и свежем canary вне заблокированных owners. Глобальный застой, retention fault, нарушенная целостность или критическая неизолированная блокировка остаются UNHEALTHY.

Gate наблюдает стабильный PID/NRestarts, heartbeat<10с, свежесть canary, реальное восстановление, safe_operational и SQLite quick_check: минимум15с устойчивого состояния в окне180с. Старый backlog age120 не замалчивается: исключение действует только при доказанном восстановлении исторического backlog. При неудаче recovery gate кандидат сохраняется, служба останавливается с точной причиной; автоматического возврата к известному неисправному runtime нет. Rollback UNKNOWN/SENDING/partial-admin guards сохранены. Автоматические объявления отключены по умолчанию; JOURNAL_RECOVERY_CONFIRMED=1 — отдельное явное решение оператора после эксплуатационного подтверждения, не результат одного health.

## Проверки и границы

Исходные430 тестов запускаются на подлинном1b35dc0 отдельно от candidate. Новые тесты покрывают legacy TERMINAL attempts2,184 записи/181PENDING/две отсутствующие metadata, пять профилей, новый GET после отказа, UNKNOWN partial-admin isolation и матрицу API. Настоящий systemd matrix:248/250/2501/mixed248 с genuine2501 failed-health reproduction268→184, новым событием после rollback, новым контрольным /version, backup/restore, rollback/reupgrade и подписанными событиями. Быстрый P0 gate отделён от15-минутного mixed ONNX/Voice HTTP-mock soak. Тесты15/300/1000/10000 backlog, полный новый fault matrix и production restore не считаются PASS без отдельных raw reports; их отсутствие указывается в итоговом отчёте.

## Backup владельца до отдельного production deployment

Для application-20261202T173247.374515Z.tar.gz.age создание и серверные integrity/key checks подтверждены, локальная расшифровка НЕ подтверждена. Скопировать encrypted archive и .sha256 штатным защищённым каналом. Сверить SHA256. На локальном компьютере найти оригинальный age identity в существующем защищённом хранилище; не показывать и не отправлять ключ разработчику. `age-keygen -y ORIGINAL_PRIVATE_IDENTITY` выводит только публичный recipient: сравнить с использованным recipient. Затем `age -d -i ORIGINAL_PRIVATE_IDENTITY -o PRIVATE_TEST_DIR/backup.tar.gz ENCRYPTED_ARCHIVE`. PRIVATE_TEST_DIR должен быть закрытым, вне production и репозитория. Сначала проверить tar paths, затем восстановить отдельно и проверить SQLite integrity, соответствие оригинальных Fernet keys и доступность сохранённых данных. Не подменять live базы, не генерировать новый identity вместо старого. Расшифрованную копию не публиковать.

Stage: /opt/telegram-journal-releases/2.5.0.2; runtime: /opt/journal-runtime-2.5.0.2. Exact final40SHA и команды предоставляются после CI. Поддерживаются authentic248/250/2501 baselines, pinned dependencies и root-owned ancestry без group/world write. Merge/force push/production deployment не выполняются без отдельного поручения. Без полного обязательного gate статус NO-GO; зелёный unittest сам по себе недостаточен.
