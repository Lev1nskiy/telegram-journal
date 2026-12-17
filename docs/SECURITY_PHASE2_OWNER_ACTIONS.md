# Phase II — действия владельца (2.5.6.2 RC)

Дата: 2026-12-17. Ветка: `opencode/security-hardening-phase2`.
Production не изменялся; ниже перечислено только то, что может сделать
владелец/уполномоченный администратор. Агент не выполняет эти действия
самостоятельно и не подписывает решения владельца.

## 1. Обязательные действия до установки

- [ ] **A1. Проверить отчёты и комплект.** Прочитать
      `dist/2.5.6.2/evidence.json`, `review.json`, отчёты Phase II, проверить
      `python3 verify_kit.py` и `sha256sum --strict -c SHA256SUMS`; убедиться,
      что `commit`/`source_sha256`/`manifest_sha256` совпадают с ожидаемыми, а
      `owner_approval=PENDING`, `deployment=NOT_DEPLOYED`.
- [ ] **A2. Дать отдельное разрешение на точный финальный SHA** и установку
      2.5.6.2 RC (это разрешение не выдаётся автоматически отчётом или
      `review.json`).
- [ ] **A3. Read-only root preflight на VPS**: проверить владельца/режим
      `/etc/telegram-journal` и `story.json` (0600 root), вложенные файлы
      `/opt/telegram-journal/app`, `/var/backups/telegram-journal-code`,
      `/var/lib/telegram-journal-deployments`, `/var/lib/telegram-journal-stories`
      (0700 journal), отсутствие лишних symlink/drop-in. Зафиксировать
      `installed.json` до установки.
- [ ] **A4. Проверить публичный age recipient**:
      `/etc/journal-backup.recipient` (root-owned 0600, формат `age1...`) или
      подготовить его для передачи вторым аргументом установщика. Приватный
      ключ расшифровки хранить вне VPS у владельца.
- [ ] **A5. Убедиться в наличии свободного места** (≥1 GiB на `/var`) и памяти
      (≥256 MiB) — установщик проверяет это повторно и откажет fail-closed.
- [ ] **A6. Проверить pending-обновления Ubuntu (16 `noble-updates`)** —
      отдельное решение; установщик 2.5.6.2 их не применяет.

## 2. Установка (после A1–A6 и разрешения A2)

- [ ] **B1.** Распаковать проверенный `source.zip` в root-owned
      `/opt/telegram-journal-releases/2.5.6.2`, проверить
      `sha256sum --strict --quiet -c SHA256SUMS` (команды в
      [SECURITY_PHASE2_DEPLOYMENT_PLAN.md](SECURITY_PHASE2_DEPLOYMENT_PLAN.md)).
- [ ] **B2.** Выполнить одну команду:
      ```bash
      sudo /bin/bash /opt/telegram-journal-releases/2.5.6.2/ops/install_2562.sh install
      ```
      (или с явным recipient вторым аргументом).
- [ ] **B3.** Сохранить вывод: `RC2562_ROLLBACK_DIR`, `RC2562_BACKUP`,
      `RC2562_RESULT`, `RC2562_INSTALLED_PENDING_LIVE_QA`; сохранить
      `result.json` и `installed.json` до/после.
- [ ] **B4.** Проверить: `systemctl is-active telegram-journal.service`,
      `NRestarts=0`, health `HEALTHY/READY`, пустые `reasons`, отсутствие
      ошибок в журнале (агрегаты, без персональных данных).

При критической ошибке установщик автоматически вернёт код 2.5.6.1 и выведет
`RC2562_ROLLED_BACK`; при необходимости ручного отката использовать
[SECURITY_PHASE2_ROLLBACK_PLAN.md](SECURITY_PHASE2_ROLLBACK_PLAN.md).

## 3. После установки

- [ ] **C1. Выполнить Live QA** по
      [SECURITY_PHASE2_LIVE_QA.md](SECURITY_PHASE2_LIVE_QA.md) (V01–V08,
      TMSC-1..6, S01–S08). Результаты фиксировать только как булевы пункты и
      обезличенные агрегаты, без ID/имён/переписок/ключей.
- [ ] **C2. Подтвердить условия Groq** через `console.groq.com` (Free Plan без
      payment method, ZDR включён, модель/лимиты доступны). При изменении
      настроек/правил — повторно подтвердить штатным
      `ops/voice_attestation.py`; календарный TTL не возвращать. Успешный ASR
      не доказывает ZDR/Free.
- [ ] **C3. Проверить `/version` = `2.5.6.2 RC`, `/voice_status`,
      `/runtime_status`** в реальном Telegram-клиенте.
- [ ] **C4. Отдельно решить**, обновлять ли `installed.json` и создавать ли
      `DEPLOYMENT_VERIFIED` после успешного Live QA. Установщик 2.5.6.2 их не
      меняет; исторический baseline 2.5.5.2 сохраняется до решения владельца.
- [ ] **C5. Решить вопрос массового объявления**: по умолчанию объявления не
      отправляются; текст для пользователей —
      `USER_ANNOUNCEMENT.md` (без SHA/тестов/внутренних статусов).

## 4. Отдельные решения (не блокируют установку, но важны)

- [ ] **D1. Systemd hardening drop-in** `ops/telegram-journal-hardened.conf`
      (`MemoryHigh=1024M`, `MemoryMax=1536M`, пустой `CapabilityBoundingSet` и
      др.): применить только после отдельного разрешения и репетиции; проверить
      `story.json` для `LoadCredential` и наблюдать память (текущий факт
      production ~608 MiB RSS / ~615 MiB cgroup). См.
      [SECURITY_PHASE2_SYSTEMD_REPORT.md](SECURITY_PHASE2_SYSTEMD_REPORT.md).
- [ ] **D2. 16 обновлений Ubuntu `noble-updates`**: отдельное окно
      обслуживания, backup и проверка health после.
- [ ] **D3. Глобальная квота профилей/диска** (`TJ-SEC-2026-013`): решить,
      нужна ли продуктовая мера при публичном росте бота.
- [ ] **D4. Юридическая оценка** трансграничной передачи голоса в Groq,
      retention резервных копий, публичного запуска Story Insights.
- [ ] **D5. Политика хранения age-backups** и безопасного удаления старых
      копий; резервное копирование вне VPS при необходимости.

## 5. Что уже сделано агентом (для сведения)

- Проведён Phase II аудит, исправлено 10 новых дефектов (1 High, 5 Medium,
  4 Low), закрыты/разобраны все предупреждения Bandit, обновлён SBOM,
  добавлены Security Gate 2.0, 1622 сценария, CI workflows, установщик с
  auto-rollback и 20 артефактов в `docs/`.
- Production не изменялся; `installed.json` не менялся; `DEPLOYMENT_VERIFIED`
  не создавался; массовые объявления не отправлялись; SSH/firewall/sudoers/
  systemd/Ubuntu не изменялись.
- Все утверждения о PASS подтверждаются артефактами на точном SHA; всё, что
  требует реальных Telegram/Groq/root/юридических действий, честно остаётся
  `NOT_VERIFIED`.
