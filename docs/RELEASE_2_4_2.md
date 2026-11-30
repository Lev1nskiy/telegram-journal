# Telegram Journal 2.4.2 RC — итоговая поставка

Дата: 30.11.2026. Статус: кандидат для живого QA, не стабильный публичный релиз. Рабочий ServerCheap не обновлялся.

База: `49c4bfae84ef6653a949220cd22d50b9b8b1722a`, 2.4.1 RC. Ветка поставки: `release/servercheap-2.4.2`. Финальный SHA и URL Pull Request сообщаются вместе с ZIP и проверяются после публикации. Пока предыдущий PR 2.4.1 открыт, новый PR сравнивается с его release-веткой, без автоматического merge в main.

## Итог

- Устранена воспроизводимая глобальная блокировка на синхронной доставке: polling, dispatch и HTTP send/files разделены.
- Durable encrypted inbox фиксируется вместе с offset до обработки; worker pools и in-flight tasks ограничены; профиль обрабатывается последовательно, SQLite соединения thread-owned, WAL/busy_timeout.
- ZIP/CSV материализуются отдельно; отправляется короткое подтверждение, готовый результат повторно проверяется. Отзыв удаляет ожидающие задания/события своего диалога; in-flight принятый HTTP нельзя считать гарантированно отозванным.
- Исправлен start boundary согласия по Telegram date, а не времени обработки; более ранние сообщения той же секунды отсечены message_id. Существующие политики и прежний архив сохранены.
- Устранён путь запуска writable interpreter/модулей journal с root-правами. Новый installer требует root-owned release/runtime и родителей, использует Python -I, tests выполняет как journal. Публичная запись использует O_NOFOLLOW directory descriptors; её права отдельно проверены при umask 077.
- Новые health/aggregate latency/error/queue/resource метрики и `/runtime_status` только для очереди отправителя. Обновлены privacy, security, manifest, зависимости и эксплуатационные инструкции.

## QA

| Проверка | Результат |
| --- | --- |
| Прежние автоматические тесты | 64 сохранены; старые polling tests явно тестируют compatibility-функцию; фикстуры времени/ID согласия адаптированы без удаления content assertions |
| Новые тесты | 18 |
| Python 3.12.3 unittest | 82 пройдено, 0 failures, 0 errors, 0 skipped в выполненном непривилегированном окружении |
| Миграция из настоящей 2.4.1 | Два профиля, разные оригинальные ключи, owner, cursor, Memory, согласия, encrypted rows и pending очереди сохранены; старый код читает базу после обновления |
| Аварийное восстановление | Дочерний процесс завершён через os._exit после durable ingest; подтверждённое событие обработано после старта. Отдельно проверен повтор apply после commit |
| Изоляция | Неправильные получатели/коды согласия исключены; разные архивы/ключи, отзыв одного профиля, scoped export и media покрыты тестами |
| Качество пакета | py_compile, bash -n, git diff --check, lock dependency compatibility, manifest и ZIP проверяются перед поставкой |
| Синтетическая нагрузка | Уровни 2/5/10/25/50/100, new/edit/delete, 45-секундная сеть и короткий soak; все SQLite integrity_check = ok, inbox опустела |
| Root deployment | Full root/systemd/age не выполнялся; guard и операции файлов тестировались без повышения прав |

Автоматическая регрессия сама по себе не подтверждает готовность реального сервера. Второй проход ревью выполнен отдельно после разработки; внешний независимый специалист не участвовал.

## Производительность

Полные числа: [PERFORMANCE_REPORT](PERFORMANCE_REPORT.md), [LOAD_TEST_REPORT](LOAD_TEST_REPORT.md), [raw JSON](performance-2.4.2.json). При одинаковой 1-секундной задержке A ответ B: 2.4.1 около 1,019 с, кандидат около 0,017 с. При реальном 45-секундном ожидании эмулятора B — около 0,017 с. Это synthetic, не Telegram.

Цели p95 /version ≤1 с и уведомлений ≤3 с не достигнуты при больших одновременных burst 25–100 / 50–100 соответственно: это отражено числами, лимит отправки не увеличен ради результата. Короткий soak около 60 с не заменяет многодневную эксплуатацию. Пиковую RAM нескольких upload по 20 МиБ ещё нужно измерить.

## Ограничения и открытые проверки

- Живой Telegram QA двух аккаунтов, full installer/root/systemd, recipient-side age decrypt/restore и реальная база VPS не проверялись.
- Поддержка одноразового скачивания не подтверждена; ограничения защиты не обходились. Прежний Probe остаётся отдельно включаемым экспериментом, временный транспорт защищённых сообщений минимизируется.
- Bot API не гарантирует exactly-once отправки, не сообщает точную причину/автора/время удаления или факт полной очистки диалога; обрабатываем только полученные ID.
- Нет жёсткой общей квоты диска/числа регистраций. Рабочий транспорт ограничен, реестр зарегистрированных пользователей и общая сумма профилей требуют эксплуатационного контроля.
- Бounded executor не гарантирует лёгкие команды при занятых CPU всеми workers; тяжёлые поиски и большой реестр требуют дальнейших замеров. Пагинация экспорта 50 версий и 16 МиБ медиа сохранена.
- 429 не содержит надёжной области лимита. Используются локальный persistent backoff, глобальный темп 20/с и ограниченная сеть; общий rate-limit Telegram может потребовать дополнительной консервативной адаптации после живого QA.
- Временная inbox шифруется, хранится до 24 ч / 10000 записей / 32 МиБ; превышение privacy TTL — fault с удалением сырых данных, не обещание бесконечного восстановления. История до согласия и не доставленные Telegram события не импортируются.
- Старый code rollback запрещён при непустой inbox. Возврат старого DB snapshot теряет последующие события и может вернуть старое согласие.

## Развёртывание

[ServerCheap: Windows PowerShell, Ubuntu, проверка и Cronitor](SERVERCHEAP_RELEASE.md). [Миграция](MIGRATION_2_4_1_TO_2_4_2.md). [Откат](ROLLBACK_2_4_2.md). [Живой протокол](LIVE_QA_2_4_2.md).

Применение к VPS — только после отдельного подтверждения владельца. SSH/UFW/Fail2ban и существующий Cronitor не перенастраивались. PR автоматически не объединяется.

## Изменённые файлы относительно 49c4bfa

Всего: 48 файлов.

- `.gitignore`
- `README.md`
- `SHA256SUMS`
- `bot_22_experimental.py`
- `dialog_archive.py`
- `docs/ARCHITECTURE.md`
- `docs/CHANGELOG.md`
- `docs/CONCURRENCY_AUDIT.md`
- `docs/DECISIONS.md`
- `docs/DEPLOYMENT.md`
- `docs/LIVE_QA_2_4_2.md`
- `docs/LOAD_TEST_REPORT.md`
- `docs/MIGRATION_2_4_1_TO_2_4_2.md`
- `docs/PERFORMANCE_REPORT.md`
- `docs/PRIVACY.md`
- `docs/PROJECT_STATUS.md`
- `docs/PUBLIC_ACCOUNTS.md`
- `docs/RELEASE_2_2_4_RC.md`
- `docs/RELEASE_2_4_1.md`
- `docs/RELEASE_2_4_2.md`
- `docs/RISKS.md`
- `docs/ROLLBACK_2_4_2.md`
- `docs/SECURITY.md`
- `docs/SERVERCHEAP_RELEASE.md`
- `docs/TEST_REPORT.md`
- `docs/performance-2.4.2.json`
- `journal_runtime.py`
- `journal_transport.py`
- `ops/backup_application.py`
- `ops/baseline_2_4_1.sha256`
- `ops/check_health.py`
- `ops/check_inbox.py`
- `ops/install_candidate.sh`
- `ops/release_files.py`
- `qa/benchmark_concurrency.py`
- `qa/reproduce_consent_boundary.py`
- `qa/test_archive_search.py`
- `qa/test_concurrency.py`
- `qa/test_dialog_archive.py`
- `qa/test_experimental.py`
- `qa/test_public_accounts.py`
- `qa/test_release_files.py`
- `qa/test_reply_media_probe.py`
- `qa/test_runtime_recovery.py`
- `qa/test_servercheap_stabilization.py`
- `qa/verify_upgrade_242.py`
- `requirements.lock`
- `requirements.txt`
