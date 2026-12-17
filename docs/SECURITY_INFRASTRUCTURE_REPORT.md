# Инфраструктурный security-аудит production VPS (read-only)

Дата: 2026-12-17. Доступ: `journaladmin` по SSH-ключу, только чтение;
sudo-пароль не запрашивался, production не изменялся. Все данные
обезличены (без IP, имён пользователей и содержимого переписки).

## 1. Фактическое состояние (подтверждено read-only командами)

| Параметр | Факт |
|---|---|
| ОС | Ubuntu 24.04.5 LTS, kernel 6.8.0-151-generic |
| Ожидающие обновления | 41 пакет (`apt list --upgradable`), в т.ч. gnupg/dirmngr/landscape-common |
| UFW | active |
| fail2ban | active |
| unattended-upgrades | active |
| AppArmor | active |
| cron / systemd-journald | active |
| Открытые порты | только TCP 22 (SSH) и локальный systemd-resolved DNS 127.0.0.53/54; публичных HTTP/HTTPS-портов нет |
| SSH effective config | `PermitRootLogin no`, `PasswordAuthentication no`, `PubkeyAuthentication yes`, `KbdInteractiveAuthentication no`, `MaxAuthTries 3` (override в `/etc/ssh/sshd_config.d/00-journal-security.conf`, root-owned 0644); базовый sshd_config содержит старые значения, перекрытые drop-in |
| Пользователи | только служебный `nobody` и административный `journaladmin` (UID 1000, `/bin/bash`); отдельный `journal` — системный пользователь службы |
| sudo | для journaladmin требуется пароль (`sudo -n` -> password required); NOPASSWD не настроен |
| Служба | `telegram-journal.service`: active/running, NRestarts=0, User=journal, UMask=0077, NoNewPrivileges=yes, PrivateTmp=yes, ProtectSystem=strict, ProtectHome=yes, ReadWritePaths=/opt/telegram-journal, StateDirectory=telegram-journal-stories |
| Capabilities | `CapabilityBoundingSet` фактически полный набор capabilities (не ограничен) |
| Память/задачи службы | RSS/MemoryCurrent ~134 MiB, TasksCurrent=8 (пик ~136 MiB по ранее снятому срезу) |
| Системные ресурсы | RAM 3915 MiB (available ~3285 MiB), swap 2047 MiB, диск / 38G: 25G занято, 13G свободно (66%) |
| Версия production | `2.5.6.1 RC`, статус `INSTALLED_PENDING_LIVE_QA`; `installed.json` остаётся baseline `2.5.5.2 RC` |

### Что не удалось проверить без sudo

- Владелец/режим `/etc/telegram-journal/*` (voice.env, story.json,
  voice-attestation.json, ключи приложений) — каталог недоступен
  journaladmin (`Permission denied`). Установщики/скрипты требуют 0600 и
  root ownership, но фактическая проверка на VPS остаётся `NOT_VERIFIED`.
- Владелец/режим `/opt/telegram-journal/app` и вложенных файлов; service
  пишет туда SQLite/health (ReadWritePaths=/opt/telegram-journal), поэтому
  доступность записи для journal ожидаема, но root ownership файлов не
  подтверждён read-only сессией.
- `/var/lib/telegram-journal-deployments/*` (root-only 0755/0644 по
  установщику) и `/var/lib/telegram-journal-stories` (0700 journal);
  проверяются через root preflight.

## 2. Оценка рисков и бесплатные меры (не применялись автоматически)

1. **Обновления безопасности (41 пакет)** — установить владельцу после
   проверки списка (`apt list --upgradable`), предпочтительно через
   штатное окно обслуживания; критических перезагрузок не выполнять без
   проверки. Это бесплатно. Риск для SSH/сервиса: стандартные пакеты
   security-updates, но требуется проверка после установки.
2. **Systemd hardening** — применить подготовленный
   `ops/telegram-journal-hardened.conf` как drop-in
   `zzz-2.5.6.1-hardening.conf` **только после** изолированной Linux
   репетиции (health/recovery/smoke/voice/story/backup/rollback). Он
   ограничивает capabilities, kernel/control-group доступ, SUID/SGID,
   personality, realtime, address families, memory/tasks/fd. Риск:
   `ProtectSystem=strict` и `ReadWritePaths` уже используются; новые
   ограничения могут затронуть локальный ONNX/LLM socket — проверять в
   lifecycle. Откат: удалить drop-in, `systemctl daemon-reload`,
   `systemctl restart telegram-journal.service`, проверить health.
3. **Старые systemd drop-in** — в каталоге остаются исторические
   `10-runtime.conf`, `99-journal-runtime.conf`, `zzz-2.5.4.conf`,
   `zzz-2.5.5.0.conf`, `zzz-2.5.5.2.conf`, `zzz-2.5.6.1.conf` и др.
   Активный ExecStart выбирается лексикографически последним
   (`zzz-2.5.6.1.conf`); старые файлы перекрываются, но создают риск
   путаницы при будущем обновлении. Рекомендуется после проверки
   `systemctl cat` и backup удалить/архивировать неиспользуемые drop-ins
   с фиксацией содержимого в rollback-каталоге. В рамках аудита **не
   удалялись**.
4. **UFW/fail2ban/unattended-upgrades/AppArmor** уже active; дополнительная
   настройка не требуется без отдельного решения. Не менять SSH/firewall
   без проверки доступа.
5. **Диск 13 GiB свободно** — достаточно для текущего backup/rollback, но
   monitoring free space (health already reports `free_disk`, low-disk
   guards 64 MiB/256 MiB) обязателен; старые age-backups требуют
   согласованного retention (юридический/эксплуатационный вопрос).
6. **Capabilities/root-owned app**: сервис работает как непривилегированный
   `journal`, но приложение и его state находятся под одним
   `/opt/telegram-journal`, доступным на запись по `ReadWritePaths`. Для
   дальнейшего усиления без изменения продукта рекомендуется вынести
   writable state (SQLite/keys/health) в отдельный StateDirectory, а код
   сделать root-owned read-only; это архитектурное изменение, требующее
   миграции и отдельного согласования. В текущем аудите не выполнялось.
7. **Cron/timers**: read-only проверка не выявила публичных сервисов;
   cron active является системным. Перед изменением проверять
   `systemctl list-timers` и `/etc/cron*` владельцем.

## 3. План безопасного внедрения hardening (черновик, не выполнен)

1. Владелец/CI на отдельном Linux стенде: применить drop-in из
   `ops/telegram-journal-hardened.conf`, выполнить
   `systemctl daemon-reload`, restart, `qa/run_hosted_release_256.sh` или
   имеющийся lifecycle, проверить `ops/check_health.py`, `recovery_gate`,
   smoke, backup/restore, Voice/Story mock, free disk.
2. Зафиксировать backup текущих drop-ins и `systemctl cat` в rollback
   каталоге.
3. На production применять только после отдельного разрешения владельца,
   в окне обслуживания, с готовым rollback: удалить hardening drop-in,
   daemon-reload, restart, health/recovery.
4. Не менять SSH/firewall/sudoers/права существующих ключей без
   отдельного согласования; не использовать NOPASSWD.

**Production в рамках аудита не изменялся.**
