# Phase II — план отката 2.5.6.2 RC

Дата: 2026-12-17. Ветка: `opencode/security-hardening-phase2`.
Production не изменялся. План описывает штатный откат **кода** (с сохранением
текущих баз) после установки 2.5.6.2 RC, а также границы аварийного
восстановления снимка.

## 1. Принципы

- Штатный rollback возвращает код и конфигурацию 2.5.6.1 RC
  (`aaeae82b03f7459d23830505e24dd7257c3af161`,
  manifest `f376390a88ebe07616cdfef410d5ad3f2f493b812990717cbd7f4b2a5d44a3cf`)
  и **сохраняет новые базы данных**.
- Полное восстановление старого age-снимка — отдельная аварийная операция:
  она может потерять сообщения, пришедшие после снимка, и не является
  обычным откатом.
- Неоднозначные доставки (`UNKNOWN`) блокируют rollback до ручного разбора
  (`ROLLBACK_BLOCKED_UNKNOWN_DELIVERY`).
- Сохраняйте `RC2562_ROLLBACK_DIR`, журналы, `result.json` и `installed.json`
  до и после операции.
- Перед плановым откатом отзовите сеансы Story Insights в Telegram; при
  аварии завершите их через «Устройства» (требование политики доступа).

## 2. Автоматический откат при ошибке установки

`ops/install_2562.sh` ставит trap после успешного backup+verify. При
критической ошибке на шагах stop/switch/migrate/drop-in/health/stability/
SQLite/Vault/queues/smoke:

1. останавливает службу и убеждается `MainPID=0`;
2. запускает `ops/prepare_rollback_2511.py --app /opt/telegram-journal/app
   --previous-version "2.5.6.1 RC"` (проверка отсутствия UNKNOWN доставок,
   подготовка rollback-манифеста);
3. возвращает предыдущий код из `$work/code` через
   `ops/release_files.py rollback --app ... --previous "$work/code"`;
4. проверяет manifest 2.5.6.1 (`f376390a…`) и отсутствие повреждений;
5. удаляет `zzz-2.5.6.2.conf`, если он совпадает с сохранённой копией, и
   делает `daemon-reload` (предыдущий `zzz-2.5.6.1.conf` не затрагивается);
6. восстанавливает копию `installed.json`, если она отличается;
7. поднимает службу и проверяет recovery; печатает `RC2562_ROLLED_BACK` и
   завершается ошибкой.

## 3. Ручной откат кода

Если установка завершилась успешно, но владелец решает откатиться (или
обнаружена проблема в Live QA), используется сохранённый каталог из вывода
установки:

```bash
sudo /bin/bash /opt/telegram-journal-releases/2.5.6.2/ops/install_2562.sh rollback /var/backups/telegram-journal-code/rc2562-XXXXXXXX
```

Скрипт проверяет, что путь соответствует
`/var/backups/telegram-journal-code/rc2562-[A-Za-z0-9]{8}`, каталог root-owned
без symlink/чужих прав, наличие `code/rollback.json`, `commit`, `manifest`,
`installed.json` и корректного пути backup. Далее:

1. останавливает `telegram-journal.service`, проверяет `MainPID=0`;
2. валидирует текущий app manifest по сохранённому `work/manifest`;
3. `prepare_rollback_2511.py` (блокировка при UNKNOWN);
4. `release_files.py rollback` возвращает код 2.5.6.1 в app;
5. валидирует manifest 2.5.6.1 (`f376390a…`);
6. удаляет `zzz-2.5.6.2.conf` (если совпадает) и `daemon-reload`;
7. при необходимости восстанавливает сохранённый `installed.json`;
8. поднимает службу, проверяет recovery (health); печатает
   `RC2562_ROLLED_BACK` и выходит с кодом 0.

После отката проверьте: служба active/running, `NRestarts=0`, health
`HEALTHY/READY`, пустые `reasons`, нет ошибок в журнале, `/version` =
`2.5.6.1 RC`, ключи и SQLite целы. `installed.json` намеренно остаётся
baseline `2.5.5.2 RC` (если владелец ранее не менял его отдельно);
`DEPLOYMENT_VERIFIED` не создаётся.

## 4. Аварийное восстановление снимка (отдельная операция)

Если повреждены данные (а не код), владелец может расшифровать age-backup,
созданный установщиком до остановки службы:
`/var/backups/telegram-journal/application-*.tar.gz.age`. Порядок: остановить
службу, расшифровать на отдельный хост/каталог приватным age-ключом,
проверить SQLite `PRAGMA integrity_check` и ключи, затем восстановить с
остановленной службой. Это **потеряет сообщения после снимка**; выполнять
только по явному решению владельца, не автоматически.

## 5. Ограничения и проверка

- В рамках Phase II выполнялась только изолированная Linux-репетиция
  lifecycle (install → backup/restore → migrate ×2 → health → crash recovery →
  rollback → reinstall) без production; результат на точном SHA фиксируется в
  `evidence.json` (`lifecycle`, `rollback`).
- Реальный откат на production не выполнялся.
- Не редактируйте вручную `installed.json`, `DEPLOYMENT_VERIFIED`, отчёты,
  `evidence.json` или `SHA256SUMS`; при сбое сначала сохраните артефакты, затем
  действуйте по этому плану.
