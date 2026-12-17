# Phase II — инфраструктурный security-аудит production VPS (read-only)

Дата: 2026-12-17. Ветка: `opencode/security-hardening-phase2`.
Доступ: существующая read-only SSH-диагностика; sudo-пароль не запрашивался,
production не изменялся. Реальные IP, имена пользователей, ключи и сырые
журналы в отчёт не включены.

## 1. Фактическое состояние (read-only)

| Параметр | Факт (2026-12-17) |
|---|---|
| ОС / ядро | Ubuntu 24.04.5 LTS, Linux 6.8.0-151-generic |
| Ожидающие обновления | 16 пакетов (`noble-updates`, явного security pocket в списке нет; установка не выполнялась) |
| UFW / fail2ban / unattended-upgrades / AppArmor | active |
| cron / systemd-journald | active |
| Сетевые порты | только TCP 22 (SSH) и локальный DNS systemd-resolved; публичных HTTP/HTTPS-портов нет |
| SSH effective config | root login запрещён, парольная аутентификация выключена, только ключ; действует drop-in `/etc/ssh/sshd_config.d/` |
| sudo | для административного пользователя требуется пароль; NOPASSWD не настроен |
| Служба | `telegram-journal.service` active/running, `NRestarts=0` |
| Runtime | `/opt/journal-runtime-2.5.6.1`, версия `2.5.6.1 RC` |
| Память службы | `MemoryCurrent≈603–615 MiB`, RSS≈608 MiB, `TasksCurrent=11` (пик по срезу) |
| Capabilities | `CapabilityBoundingSet` фактически полный (не ограничен) |
| `systemd-analyze security` | `8.3 EXPOSED` (базовый unit без полного hardening profile) |
| `/etc/telegram-journal` | 0700, root-owned (содержимое без sudo не читается) |
| `/opt/telegram-journal` | 0750 journal:journal; вложенный `app` без sudo не проверен |
| `/var/lib/telegram-journal-stories` | 0700 journal:journal |
| `installed.json` | исторический baseline `2.5.5.2 RC`; production фактически `2.5.6.1 RC` в статусе `INSTALLED_PENDING_LIVE_QA`; `DEPLOYMENT_VERIFIED` отсутствует |
| Hardening drop-in | `ops/telegram-journal-hardened.conf` подготовлен в ветке, на production **не применялся** |

## 2. Что не удалось проверить без sudo / отдельного разрешения

- Владелец, режим и отсутствие symlink у `/etc/telegram-journal/*`
  (`story.json`, `voice.env`, attestation, ключи) и у вложенных файлов
  `/opt/telegram-journal/app` — фактическая root-проверка остаётся
  `NOT_VERIFIED`.
- `/var/lib/telegram-journal-deployments/*`, `/var/backups/telegram-journal/*`
  — только чтение метаданных каталогов; root-owned preflight не выполнялся.
- Содержимое pending-обновлений Ubuntu и необходимость перезагрузки —
  отдельное решение владельца.
- Реальный backup/decrypt/restore на VPS и Live QA Telegram/Groq — не
  выполнялись (production не изменялся).

## 3. Оценка рисков (без изменений production)

1. **Полный `CapabilityBoundingSet` и отсутствие расширенного hardening** —
   при компрометации процесса `journal` доступно больше привилегий, чем
   необходимо. Подготовлен drop-in с `MemoryHigh=1024M`/`MemoryMax=1536M`,
   `MemorySwapMax=0`, `CapabilityBoundingSet=`, `ProtectKernel*`,
   `ProtectControlGroups`, `RestrictSUIDSGID`, `RestrictRealtime`,
   `RestrictAddressFamilies`, `SystemCallArchitectures=native` (см.
   [SECURITY_PHASE2_SYSTEMD_REPORT.md](SECURITY_PHASE2_SYSTEMD_REPORT.md)).
   Не применять без отдельного разрешения и репетиции.
2. **16 ожидающих обновлений `noble-updates`** — бесплатно устанавливаются
   владельцем после просмотра списка; автоматически не выполнялись.
3. **Root-права каталогов не подтверждены** — выполнить read-only root
   preflight/stat/namei владельцу; установщик 2.5.6.2 сам проверяет
   root-ownership стадии, `/etc/telegram-journal`, runtime и backup-каталогов
   до остановки службы.
4. **Память ~608 MiB RSS выше прежних 134 MiB** — production вырос после
   установки 2.5.6.1; лимиты профиля подняты до 1024/1536 MiB, чтобы не
   вызвать OOM. Требуется наблюдение после установки; `MemorySwapMax=0`
   сохранён.
5. **`installed.json` остаётся baseline 2.5.5.2** — установщик 2.5.6.2
   намеренно не перезаписывает `installed.json` и не создаёт
   `DEPLOYMENT_VERIFIED`; изменение статуса — отдельное решение владельца
   после Live QA.
6. **Доступ к секретам у root/оператора** — шифрование профилей не является
   защитой от root; минимизация доступа и ротация ключей остаются задачами
   эксплуатации.
7. **Резервные копии** — age-шифрование и проверка целостности реализованы;
   срок хранения и наличие публичного age recipient на VPS проверяет
   владелец. Установщик читает `/etc/journal-backup.recipient` или принимает
   recipient аргументом.

## 4. Рекомендованный порядок действий владельца (не выполнялся)

1. Прочитать [SECURITY_PHASE2_OWNER_ACTIONS.md](SECURITY_PHASE2_OWNER_ACTIONS.md).
2. Read-only проверить root-права и наличие `/etc/journal-backup.recipient`.
3. После отдельного разрешения на точный SHA — установить 2.5.6.2 RC
   штатным `ops/install_2562.sh` (backup до остановки службы, auto-rollback).
4. Выполнить Live QA по [SECURITY_PHASE2_LIVE_QA.md](SECURITY_PHASE2_LIVE_QA.md).
5. Отдельно решить вопросы systemd hardening drop-in, 16 обновлений Ubuntu и
   `installed.json`/`DEPLOYMENT_VERIFIED`.

Production в рамках Phase II **не изменялся**: не выполнялись install,
systemctl start/stop, apt, запись в `/opt`/`/etc`/`/var/lib`, изменение
`installed.json`, SSH/firewall/sudoers/ключей и массовые уведомления.
