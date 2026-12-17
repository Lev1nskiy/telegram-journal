# VPS Hardening Readiness Report — 2.5.7.1 RC

Только read-only диагностика без изменения SSH/firewall/systemd/root/пакетов/сети/пользователей/ключей; production не изменялся.

## Наблюдения (read-only, без sudo-пароля)
- ОС: Ubuntu 24.04.5 LTS, kernel 6.8.0-151-generic x86_64; память ~3915 MiB total, available ~2827 MiB; диск `/` 38G, свободно 13G (68% занято).
- Служба `telegram-journal.service`: active/running, MainPID 211080 (на момент проверки), NRestarts=0, User=journal, WorkingDirectory=/opt/telegram-journal/app, Description `Telegram Journal 2.5.6.2 RC` (production не обновлялся).
- Слушающие сокеты: SSH TCP 22 (IPv4/IPv6), локальный systemd-resolved DNS 53 (127.0.0.53/54); других публичных TCP/UDP портов в `ss -lntup` не видно.
- `fail2ban.service`: active (детали jail требуют sudo-пароль — NOT_VERIFIED в этой сессии).
- UFW: `ufw status` требует sudo-пароль → **NOT_VERIFIED** (не запрашивался и не изменялся); AppArmor `aa-status` также требует sudo-пароль → **NOT_VERIFIED**.
- Доступные обновления Ubuntu: `apt list --upgradable` показывает пакеты `dirmngr/gnupg*`, `landscape-common`, `nftables/libnftables1` и др. — **не устанавливались**.
- Права: `/etc/telegram-journal` 0700 root:root; `/opt/telegram-journal` 0750 journal:journal; `/var/backups/telegram-journal` 0700 root:root; `/var/backups/telegram-journal-code` 0700 root:root; `/var/lib/telegram-journal-deployments` 0755 root:root; `/home/journaladmin` ~649M. Runtime-каталоги `/opt/journal-runtime-*` присутствуют для многих версий (исторические), production runtime 2.5.6.2.
- Staging старого комплекта 2.5.7 (`/home/journaladmin/rc257-kit-a805021` и wrapper) присутствует; новый staging 2.5.7.1 подготавливается отдельно, production `/opt/telegram-journal-releases/2.5.7.1` отсутствует.

## Рекомендации отдельного hardening-релиза
1. Получить root-подтверждение UFW/AppArmor/fail2ban jail и применить минимальные правила только после согласования.
2. Настроить автоматические security updates с окном обслуживания; обновить `gnupg`/`nftables`/`landscape-common` после backup и проверки.
3. Проверить root/systemd hardening drop-in, права backup-каталогов и ротацию старых runtime-каталогов (осторожно, не удаляя нужный rollback baseline).
4. Ограничить SSH (желательно key-only, отключить пароль после проверки доступа владельцем), аудит открытых портов и мониторинг без платных сервисов.

Пункты, требующие root/изменений, остаются **NOT_VERIFIED**; в 2.5.7.1 никакие системные настройки не изменялись.
