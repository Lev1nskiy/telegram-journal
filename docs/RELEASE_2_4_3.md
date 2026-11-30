# Telegram Journal 2.4.3 RC — Telegram-Native Access Architecture

30.11.2026. База: 79b06bd66ffdf67b67ee234752ce9895ad14f2f6, release/servercheap-2.4.2. Ветка поставки release/servercheap-2.4.3. Финальный SHA и URL PR проверяются после публикации и сообщаются с ZIP. Main автоматически не объединяется, рабочий ServerCheap не обновляется.

## Результат

Подтверждённая причина асимметрии — ранний return DialogArchive.route() при отсутствии вручную созданной ja_policy. NativeAccess автоматически создаёт стандартную политику нового доступного обычного диалога; primary и дополнительные владельцы проходят одну модель. Старые active/pending/blocked и сроки не расширяются. Технический доступ остаётся в Telegram, сохранение и выдача проходят отдельные внутренние проверки.

/start и /help актуализированы; /dialogs показывает полученные диалоги, /privacy объясняет обработку, /archive_delete удаляет архив и прекращает хранение. Убраны обязательное ручное обнаружение ID, /archive_offer, подтверждение каждого нового стандартного архива, /memory_on для новых native диалогов и устаревшее предложение /timer на /start bizChat. Физически старые команды не удалены: сохранена совместимость старых policies/offers/aliases. Дополнительной цепочки фактов или новых продуктовых модулей нет.

Единые первоначальные функции: Journal/обработка/правки собеседника/удаления/обычные вложения/поиск/файлы/ZIP/CSV/Memory/Runtime Status, изоляция и шифрование. Собственные правки тихие. Новое хранение 30 дней от отправки; существующие дедлайны и короткие сроки не увеличены, старый Memory optout сохранён. Диагностика и Probe не расширены.

## Проверки

100 unittest (82 сохранённых/адаптированных + 18 новых), 0 failures/errors/skipped на Python 3.12.3. Аварийное завершение реального дочернего процесса, inbox replay, 429/503, сетевой timeout и независимость пользователя от экспорта другого сохранены. Миграция двух синтетических профилей подлинной 2.4.2 сохранила все старые строки/ключи/owner/mappings/cursor/очереди/Memory/запреты/сроки; старый код читает базы после открытия кандидатом; acknowledged inbox применена один раз. Живые базы не открывались.

Нагрузка 2..100 сопоставлена с настоящей 2.4.2 в независимых процессах; HTTPX MockTransport и реальные Runtime/SQLite/Fernet. 45-секундный slow recipient не блокировал второго (0.018 с). 60.54 с / 600 команд: p95 0.909 с, peak RSS 48.72 МиБ, CPU 15.22% одного ядра. Короткий холодный RSS рос, длительная стабильность не доказана. При 100-командном burst p95 ~4.933 с; ограничение отправки 20/с оставлено, ёмкость 100 пользователей не подтверждается. Полные числа и оговорки — [QA](QA_2_4_3.md).

Installer исправлен без ослабления root trust: явные фазы ошибок, безопасный root-runtime, права при umask 077, сохранение старых backup children, baseline 2.4.2 и конкретного undo set, фактические ExecStart/Description, остановка кандидата перед восстановлением. 10-runtime.conf и description.conf не удаляются; 99-journal-runtime.conf и отдельный zz-journal-description.conf сохраняются/восстанавливаются. Inbox обеих версий совместима и сохраняется.

## Ограничения

HTTP Bot API не предоставляет recipients/full list или проверку исключения отдельного чата; отсутствие событий не доказательство запрета. GET connection не решает это ограничение. Не известны инициатор/точное время удаления. Старые недоставленные версии/история не восстанавливаются; protected/ephemeral контент не обходится. Exactly-once внешних отправок не гарантируется; in-flight Telegram request может завершиться после отключения. Нет глобальной жёсткой квоты диска/регистраций. Full root/systemd/age/decrypt/restore, живые аккаунты и многодневный QA пока не выполнены. Это RC, не подтверждённый стабильный публичный сервис.

## Документы

- [Аудит причин и изменений](AUDIT_2_4_3.md)
- [Архитектура](ARCHITECTURE.md) и [доступ](TELEGRAM_NATIVE_ACCESS.md)
- [Миграция](MIGRATION_2_4_2_TO_2_4_3.md)
- [Обновление ServerCheap](SERVERCHEAP_RELEASE.md)
- [Откат](ROLLBACK_2_4_3.md)
- [Live QA](LIVE_QA_2_4_3.md)

## Изменённые файлы

Всего 45 файлов относительно baseline.

- `README.md`
- `SHA256SUMS`
- `archive_search.py`
- `bot_22_experimental.py`
- `dialog_archive.py`
- `docs/ARCHITECTURE.md`
- `docs/ARCHIVE_SEARCH.md`
- `docs/AUDIT_2_4_3.md`
- `docs/CHANGELOG.md`
- `docs/DEPLOYMENT.md`
- `docs/LIVE_QA_2_4_3.md`
- `docs/LOAD_TEST_REPORT.md`
- `docs/MIGRATION_2_4_2_TO_2_4_3.md`
- `docs/PERFORMANCE_REPORT.md`
- `docs/PRIVACY.md`
- `docs/PROJECT_STATUS.md`
- `docs/PUBLIC_ACCOUNTS.md`
- `docs/QA_2_4_3.md`
- `docs/RELEASE_2_4_3.md`
- `docs/RISKS.md`
- `docs/ROLLBACK_2_4_3.md`
- `docs/SECURITY.md`
- `docs/SERVERCHEAP_RELEASE.md`
- `docs/TELEGRAM_NATIVE_ACCESS.md`
- `docs/TEST_REPORT.md`
- `docs/performance-2.4.3.json`
- `journal_access.py`
- `journal_accounts.py`
- `journal_memory.py`
- `journal_runtime.py`
- `ops/backup_application.py`
- `ops/baseline_2_4_2.sha256`
- `ops/install_candidate.sh`
- `ops/release_files.py`
- `qa/benchmark_concurrency.py`
- `qa/benchmark_native_243.py`
- `qa/test_archive_search.py`
- `qa/test_dialog_archive.py`
- `qa/test_native_access.py`
- `qa/test_public_accounts.py`
- `qa/test_regression_21.py`
- `qa/test_release_files.py`
- `qa/test_servercheap_stabilization.py`
- `qa/verify_upgrade_243.py`
- `requirements.txt`
