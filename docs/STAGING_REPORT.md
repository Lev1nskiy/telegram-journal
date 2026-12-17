# Staging Report — 2.5.7.1 RC

Staging на VPS выполняется после сборки и публикации финального комплекта: копирование `dist/2.5.7.1/` в `/home/journaladmin/rc2571-kit-<short>`, проверка `sha256sum --strict -c SHA256SUMS`, `verify_kit.py --kit`, `bash -n` скриптов; production не изменяется. Фактический путь, SHA комплекта и вывод проверок фиксируются в `evidence.json` (`staging`) и итоговом ответе владельцу; до выполнения статус staging — `NOT_VERIFIED`, после проверки — `STAGING_VERIFIED`.

- Правило: staging-каталог создаётся только в домашнем каталоге `journaladmin` (или отдельном согласованном пути), не в `/opt`, `/etc`, `/var/lib`; запуск службы/systemd/миграций не выполняется.
- Проверяются: 39+ файлов комплекта (включая reports/), SHA256SUMS, ZIP comment = commit, `verify_kit.py` PASS, `owner_approval=PENDING`, `deployment=NOT_DEPLOYED`, отсутствие секретов/реальных данных, `bash -n` для install/observe/wrapper.
- Production-состояние проверено read-only: служба `telegram-journal.service` active/running, NRestarts=0, Description `Telegram Journal 2.5.6.2 RC`, `/opt/telegram-journal-releases/2.5.7.1` отсутствует; production не изменялся.
