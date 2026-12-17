# Migration Report — 2.5.7.1 RC

## Поддерживаемые пути
1. `2.5.6.2 RC` (`0774083d7dea492fcc6c256dae2855ca7dc066a4`) → `2.5.7.1 RC`.
2. `2.5.7 RC` (`a805021fcb98281419248769ed8a89caee4761cc`) → `2.5.7.1 RC`.

Установщик `ops/install_2571.sh` определяет фактический установленный manifest (`SHA256SUMS` SHA-256):
- `8e1f4ce1…` → baseline `2.5.6.2 RC`, runtime `/opt/journal-runtime-2.5.6.2`;
- `5277addae…` → baseline `2.5.7 RC`, runtime `/opt/journal-runtime-2.5.7`;
- иной manifest → fail-closed `UNSUPPORTED_INSTALLED_MANIFEST`.

## Миграция
`ops/migrate_2571.py` вызывает аддитивную `ops/migrate_2561.py` (которая вызывает `ops/migrate_256.py`); деструктивных изменений схемы/search-index в 2.5.7.1 нет. Сохраняются: профили, разрешённые подключения, архив/медиа, история версий, задачи/сроки/напоминания, настройки, feedback, зашифрованные данные/ключи, очереди и допустимый поисковый индекс. Автоматическая массовая очистка задач и восстановление удалённых задач не выполняются. Миграция запускается дважды для проверки идемпотентности.

## Доказательства
- Linux lifecycle rehearsal `qa/linux_release_2571.py` / `qa/run_hosted_release_2571.sh` выполняет оба пути в изолированном transient systemd unit без сети/root capabilities; backup/restore, migration ×2, rollback/reinstall, crash/receipt; источник 2.5.6.2 и источник 2.5.7 имеют ZIP comment = точный SHA и проверенные manifest.
- CI artifact `rc2571-lifecycle` содержит `linux-rehearsal-2571-from-2562.json` и `linux-rehearsal-2571-from-257.json`; статусы привязаны к финальному SHA в `evidence.json`.
- Ограничение: production migration не выполнялась без разрешения владельца; перед установкой installer делает backup и проверяет его.
