# Phase II — план контролируемой установки 2.5.6.2 RC

Дата: 2026-12-17. Ветка: `opencode/security-hardening-phase2`.
**Production не изменялся и не изменяется по этому документу без отдельного
разрешения владельца на точный SHA релизного комплекта.** План описывает
автоматизированный сценарий `ops/install_2562.sh`, проверяемый в изолированной
Linux-репетиции (`rc2562.yml`, артефакт lifecycle).

## 1. Что требуется до установки

1. Отдельное разрешение владельца на точный commit SHA и SHA-256 релизного
   комплекта (`evidence.json`/`review.json`; `owner_approval=PENDING` до этого).
2. Проверенный комплект: `python3 verify_kit.py` → PASS,
   `sha256sum --strict -c SHA256SUMS` → PASS, ZIP comment `source.zip` равен
   commit SHA, внутренний `SHA256SUMS` совпадает с manifest.
3. На VPS: Ubuntu 24.04, Python 3.12, `age`, пользователь `journal`, активная
   `telegram-journal.service`, свободно ≥1 GiB на `/var` и ≥256 MiB памяти
   (проверяет сам установщик), `/etc/telegram-journal/story.json` — 0600
   root-owned с валидными `api_id`, `api_hash`, `key`.
4. Публичный age recipient: `/etc/journal-backup.recipient` (0600/root) или
   передан вторым аргументом `install` (формат `age1...`). Приватный ключ
   расшифровки на VPS не требуется для установки, но нужен владельцу для
   проверки/восстановления.
5. Read-only root preflight прав (`/etc/telegram-journal`,
   `/opt/telegram-journal/app`, `/var/backups/telegram-journal-code`,
   `/var/lib/telegram-journal-deployments`) и отсутствие чужих/незавершённых
   drop-in.

## 2. Подготовка stage (root-owned)

Комплект распаковывается в `/opt/telegram-journal-releases/2.5.6.2` из
`source.zip` так, чтобы все файлы и родительские каталоги принадлежали root и
не были доступны на запись group/other (установщик проверяет это сам и
откажет при нарушении):

```bash
sudo install -d -o root -g root -m 0755 /opt/telegram-journal-releases
sudo install -d -o root -g root -m 0755 /opt/telegram-journal-releases/2.5.6.2
sudo python3 -m zipfile -e /path/to/kit/source.zip /opt/telegram-journal-releases/2.5.6.2
sudo chown -R root:root /opt/telegram-journal-releases/2.5.6.2
sudo chmod -R go-w /opt/telegram-journal-releases/2.5.6.2
cd /opt/telegram-journal-releases/2.5.6.2
sudo sha256sum --strict --quiet -c SHA256SUMS && echo STAGE_OK
```

Путь stage фиксирован в скрипте; запускать только
`/opt/telegram-journal-releases/2.5.6.2/ops/install_2562.sh` от root.

## 3. Одна команда установки (после отдельного разрешения владельца)

```bash
sudo /bin/bash /opt/telegram-journal-releases/2.5.6.2/ops/install_2562.sh install
```

Если recipient не лежит в `/etc/journal-backup.recipient`, он передаётся
вторым аргументом: `... install age1...`.

### Что делает сценарий (порядок обязателен)

1. Проверяет root-ownership stage и родителей, отсутствие symlink,
   `realpath $0`, блокировку `flock`, версию/валидность production manifest
   `f376390a…` (2.5.6.1 RC) и stage manifest.
2. Проверяет `age`, пользователя `journal`, диск/память, активность службы,
   root-only `/etc/telegram-journal/story.json` (0600) и валидность
   `api_id`/`api_hash`/`key`.
3. Создаёт/проверяет root-owned venv `/opt/journal-runtime-2.5.6.2` и
   устанавливает зависимости по `requirements.lock` и
   `requirements-story.lock --require-hashes`; проверяет импорты, search model
   assets, `deployment_smoke.py`, `preflight_2451.py`.
4. Создаёт rollback-каталог
   `/var/backups/telegram-journal-code/rc2562-XXXXXXXX` (0600/0700 root),
   сохраняет `installed.json` (только копию для контроля неизменности), commit
   metadata и hash `SHA256SUMS`.
5. **До остановки службы** запускает `ops/backup_application.py` (age +
   SQLite backup) и проверяет backup через
   `ops/deployment_receipt_2511.py --verify-backup`. Только после успешной
   проверки ставится trap auto-rollback.
6. Останавливает `telegram-journal.service`, проверяет `MainPID=0`,
   повторно валидирует production manifest, применяет
   `ops/release_files.py install` (сохраняя предыдущий код в rollback-каталог),
   валидирует новый manifest, дважды запускает идемпотентную
   `ops/migrate_2562.py` от `journal`.
7. Устанавливает drop-in
   `/etc/systemd/system/telegram-journal.service.d/zzz-2.5.6.2.conf`
   (`LoadCredential=journal-story:/etc/telegram-journal/story.json`,
   `StateDirectory`, `ExecStart` на runtime 2.5.6.2), `daemon-reload`.
8. Проверяет: запуск и `HEALTHY/READY` через `recovery_gate_2503.py`;
   стабильность 10 секунд (`MainPID` не меняется, `NRestarts=0`);
   `PRAGMA quick_check` всех профильных SQLite и Vault Story; отсутствие
   `unknown` в outbox и корректность `.journal-health.json`; smoke;
   права/владельца `/var/lib/telegram-journal-stories` (0700 journal);
   неизменность `installed.json`.
9. Пишет `/var/backups/telegram-journal-code/rc2562-XXXXXXXX/result.json`
   со статусом `INSTALLED_PENDING_LIVE_QA`, `deployment_verified=false`,
   `announcement_enabled=false`, списком пройденных проверок; печатает
   `RC2562_ROLLBACK_DIR`, `RC2562_BACKUP`, `RC2562_RESULT`,
   `RC2562_INSTALLED_PENDING_LIVE_QA`.

Сценарий **не** отправляет массовые объявления, **не** создаёт
`DEPLOYMENT_VERIFIED`, **не** перезаписывает `installed.json`, **не**
применяет полный systemd hardening drop-in, **не** обновляет Ubuntu/SSH/
firewall/sudoers/ключи.

### Автоматический откат

При любой критической ошибке после backup trap вызывает `restore()`:
останавливает службу, проверяет `MainPID=0`, запускает
`ops/prepare_rollback_2511.py` (блокирует откат при неоднозначных доставках),
возвращает код `release_files.py rollback --previous <rollback>/code`,
валидирует manifest 2.5.6.1, удаляет свой drop-in (только если он совпадает с
сохранённой копией), при необходимости восстанавливает сохранённый
`installed.json`, поднимает службу и проверяет recovery. Выводит
`RC2562_ROLLED_BACK` и завершается с ошибкой.

## 4. После установки

- Статус production: `INSTALLED_PENDING_LIVE_QA`, `DEPLOYMENT_VERIFIED` не
  создаётся.
- Владелец выполняет Live QA по
  [SECURITY_PHASE2_LIVE_QA.md](SECURITY_PHASE2_LIVE_QA.md), проверяет
  `/version` = `2.5.6.2 RC`, `/runtime_status`, `/voice_status`, здоровье
  службы и отсутствие ошибок в журнале (агрегаты, без персональных данных).
- Сохранить `RC2562_ROLLBACK_DIR`, `result.json`, `installed.json` до/после и
  отчёт установки.
- Отдельным решением владельца: обновление `installed.json`/статуса после
  Live QA, применение systemd hardening, установка 16 обновлений Ubuntu,
  массовые объявления (по умолчанию не отправляются).

## 5. Ограничения

- Реальная установка на production в рамках Phase II **не выполнялась**;
  сценарий проверен синтаксически/статически и в изолированной Linux-
  репетиции (см. `evidence.json` → `lifecycle`).
- Отсутствие `/etc/journal-backup.recipient` или неверные права приведут к
  остановке до внесения изменений (fail-closed).
- Полное восстановление старого снимка — отдельная аварийная операция (см.
  [SECURITY_PHASE2_ROLLBACK_PLAN.md](SECURITY_PHASE2_ROLLBACK_PLAN.md)).
