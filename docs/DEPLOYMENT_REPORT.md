# Deployment Report — 2.5.7.1 RC

## Текущее состояние
- Production: **NOT_DEPLOYED**; установленная версия, подтверждённая read-only проверкой: `2.5.6.2 RC` (`0774083d7dea492fcc6c256dae2855ca7dc066a4`), служба active/running, NRestarts=0. Production-файлы, systemd drop-in, package/SSH/firewall/root permissions не изменялись.
- Рабочая версия-источник: `2.5.7 RC` (`a805021fcb98281419248769ed8a89caee4761cc`); целевая: `2.5.7.1 RC`, ветка `opencode/2.5.7.1`; точный финальный SHA — в `evidence.json`.
- Разрешение владельца: **PENDING**; владелец должен независимо одобрить точный SHA и выполнить одну SSH-команду установки (пароль sudo вводится в терминале владельцем).

## Установка (после разрешения)
1. Проверить `dist/2.5.7.1/` (`verify_kit.py`, SHA256SUMS), `review.json` (`READY_TO_DEPLOY`, `owner_approval=PENDING`, `deployment=NOT_DEPLOYED`).
2. Выполнить одну SSH-команду из `INSTALL.md`/итогового отчёта: wrapper проверяет staging, preflight, создаёт/проверяет backup **до** остановки службы, распаковывает stage в `/opt/telegram-journal-releases/2.5.7.1`, устанавливает код, дважды запускает `migrate_2571.py`, обновляет drop-in `zzz-zz-2.5.7.1.conf`, проверяет Health/Recovery/SQLite/Vault/queues/smoke/stability, формирует `result.json` со статусом `INSTALLED_PENDING_LIVE_QA`.
3. При критическом сбое auto-rollback возвращает фактическую предыдущую версию (2.5.6.2 или 2.5.7) и проверяет Health/Recovery. `installed.json` не перезаписывается; `DEPLOYMENT_VERIFIED` не создаётся.
4. После установки владелец выполняет Live QA по LIVE_QA_PLAN.md и 24-часовое наблюдение OBSERVATION_PLAN.md; только после этого возможен статус `DEPLOYMENT_VERIFIED`.

## Ограничения
Production Live QA, 24-часовое наблюдение, реальный Groq ASR, production root/systemd hardening и Google Drive Workspace — NOT_VERIFIED. Автоматическая рассылка объявления не выполняется.
