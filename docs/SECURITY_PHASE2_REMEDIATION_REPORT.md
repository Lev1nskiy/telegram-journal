# Phase II — отчёт об исправлениях безопасности (2.5.6.2 RC)

Дата: 2026-12-17. Ветка: `opencode/security-hardening-phase2`.
Production не изменялся; исправления находятся в ветке и покрыты синтетическими
регрессиями. Полный реестр — [`SECURITY_PHASE2_FINDINGS.json`](SECURITY_PHASE2_FINDINGS.json).

## 1. Исправления кода

### 1.1. `journal_runtime.py` / `control_plane.py` / `ingress_recovery.py`

- `Runtime.ingest` теперь сначала применяет `minimize(update)` и уже по
  redacted payload вычисляет owner/lane/scope/control; защищённые и ephemeral
  direct `/version`/`/help`/`/runtime_status` больше не создают контрольную
  строку с удалённым текстом.
- `ControlPlane.enqueue` при malformed/redacted row не бросает исключение, а
  безопасно `resolve(REJECTED, CONTROL_AUTH_FAILED)` и учитывает метрику.
- `Runtime.schedule` перехватывает исключения control-очереди и отклоняет
  строку, не допуская fatal остановки runtime (`TJ-SEC-2026-016`).
- `valid_update` отклоняет update с более чем одним event key (`message`,
  `callback_query`, `business_connection`, `business_message`,
  `edited_business_message`, `deleted_business_messages`) — закрыт
  owner/lane mismatch (`TJ-SEC-2026-017`).
- `Runtime.wait_ingress_idle` и `_notify_ingress_waiters` добавлены для
  детерминированной синхронизации тестов (без polling-задержек); уведомление
  вызывается при каждом `recovery.resolve`, включая control/expiry.
- `ingress_recovery.resolve` уведомляет ожидающих о завершении ingress.

### 1.2. `reminders_llm.py`

- Введены `_normalized_host`, `_public_ip`, `_resolve_public_host`: при
  реальном соединении все A/AAAA записи проверяются на globally routable
  (private/loopback/link-local/multicast/reserved/unspecified/CGNAT
  отклоняются); соединение пинится на проверенный IP через `httpcore`
  backend, TLS SNI/сертификат остаётся исходным hostname.
- `url()` запрещает trailing-dot localhost, `.local`, `.internal`,
  single-label hostnames, credentials/fragment, не-public literal IP.
- Ответ читается потоково (`client.stream` + `iter_bytes`) с лимитом
  `max_response_bytes`; локальный UDS путь нормализуется `posixpath.normpath`
  и должен быть ровно файлом внутри `/run/telegram-journal-llm/` без `..`.
- `injection_flags` безопасно возвращает False для non-str.
- Внешний LLM по-прежнему отключён по умолчанию и требует consent+key.

### 1.3. `voice_runtime.py` / `voice_asr.py`

- Half-open probe больше не застревает: при non-provider `ASRError`
  (QUOTA/REJECTED/CREDENTIALS/MODEL/ATTESTATION) вызывается
  `record_success`, при unexpected exception — `record_failure`; отдельные
  rate/auth/model latches сохраняются (`TJ-SEC-2026-019`).
- `VoiceConfig.environment`: policy v2 с отсутствующим/невалидным
  32-hex `VOICE_ATTESTATION_SCOPE` переводится в legacy policy 0, поэтому
  `evaluate_voice_availability` возвращает `ATTESTATION_POLICY_REVIEW_REQUIRED`
  и не открывает Voice fail-open (`TJ-SEC-2026-023`).
- `time`/календарный TTL не возвращены; `VOICE_ATTESTATION_POLICY=2`,
  scope binding и fail-closed ZDR/Free/биллинг сохранены.

### 1.4. `journal_broadcast.py` / `broadcast_admin.py`

- `BroadcastManager.get(owner, ident)` проверяет `campaign['owner']`:
  ручная кампания доступна только создавшему её admin; `owner == 0`
  (системные deployment announcements) разрешён всем настроенным admin.
- `broadcast_admin.listing` пропускает чужие кампании и показывает только
  доступные текущему admin (до 10 кнопок).
- `jb:`/`jbc:` callback handlers теперь fail PermissionError для чужой
  кампании; `confirmed_by` и idempotency ledger сохранены (`TJ-SEC-2026-020`).

### 1.5. `memory_tasks.py`

- `clear_all_tasks` выбирает все active-status rows owner (по статусу и
  deadline через `is_active_status`), не отфильтровывая временно отключённые
  диалоги без conn / cid-mismatch; для каждой строки выполняется
  tombstone/discard delivery/delete.
- Перед SELECT берётся `BEGIN IMMEDIATE` (если транзакция ещё не открыта),
  что закрывает read-then-write гонку с другим profile writer
  (`TJ-SEC-2026-021`); watermark/generation/tombstone контракт `stamp <
  watermark` сохранён (TJ-SEC-2026-003 — false positive).

### 1.6. `archive_media.py` / `bot_22_experimental.py` / `journal_transport.py`

- `archive_media.hardened_opener()` = `build_opener(ProxyHandler({}),
  NoRedirect())`; `fetch_file` использует его, сохраняя проверку путей,
  лимит 20 MiB и NoRedirect.
- `bot_22_experimental.telegram` использует hardened opener (с
  backward-compatible тестовым hook), читает sync-ответ с лимитом 4 MiB и
  error-body 256 KiB; токен/URL/body не попадают в ошибки.
- `journal_transport.AsyncTelegram` перехватывает неожиданные transport
  exceptions и мапит в sanitized `ApiError(503, network)`, не пропуская
  сообщение исключения с URL/токеном (`TJ-SEC-2026-022`).
- `ops/emergency_notify.send_one` проверяет `isinstance(result, dict)` внутри
  try; non-dict ответы становятся `UNKNOWN_DELIVERY` без падения
  (`TJ-SEC-2026-025`).

### 1.7. SQLite/архив/файлы и edge cases

- `DialogArchive.route` и `capture` обрабатывают только строковые
  text/caption; malformed int text не вызывает `AttributeError` в
  `entities()` (`TJ-SEC-2026-025`).
- `journal_storage.MediaBudget.claim` отклоняет non-positive/non-finite/
  boolean raw_bytes (возвращает `(0,0)`), не создавая отрицательный резерв.
- `qa/security_gate_2561.check_dependency_pins` разрешает только локальный
  include `-r requirements[-nlp|-search|-story].lock`; `--extra-index-url`,
  `--find-links`, `-e`, VCS/remote options дают FAIL (`TJ-SEC-2026-024`).
- `ops/migrate_2562.py` — идемпотентная обёртка над additive 2.5.6.1
  reconciliation; данные/ключи не удаляются и не переписываются.

### 1.8. CI, systemd и релизный контур

- Добавлен `qa/security_gate_2562.py` (fast/release/deep) и
  `.github/workflows/security-gate-2562.yml`.
- Добавлены `.github/workflows/rc2562.yml`,
  `qa/linux_release_2562.py`, `qa/run_hosted_release_2562.sh` (baseline
  2.5.6.1 → candidate 2.5.6.2).
- Добавлены `.github/workflows/phase2-qa-2562.yml`,
  `qa/repeat_flaky_phase2.py`, `qa/benchmark_security_phase2.py`.
- `ops/install_2562.sh` — автоматизированный controlled install/rollback:
  preflight, backup+verify до stop, stage/runtime/deps, manifest, migration
  twice, health/recovery, SQLite/Vault/queues/smoke, stability, auto rollback;
  `installed.json` не перезаписывается, `DEPLOYMENT_VERIFIED` не создаётся.
- `ops/telegram-journal-hardened.conf`: MemoryHigh=1024M/MemoryMax=1536M
  (по факту production RSS ~608 MiB / cgroup ~615 MiB), MemorySwapMax=0;
  остальные директивы проверены на совместимость; production drop-in не
  применялся.
- `release_notes.json`, `VERSION`, `bot.VERSION`, `ops/deployment_receipt_2511.py`
  и `ops/prepare_rollback_2511.py` переведены на `2.5.6.2 RC` с сохранением
  legacy-версий; `release_notes.json` написан для пользователей без
  внутренних SHA/тестов/модулей.

## 2. Совместимость, данные и rollback

- Схемы SQLite, ключи, формат `queue`/`jr_inbox`, backup/restore и
  deployment receipts не менялись; миграция 2.5.6.2 additive/idempotent.
- Изменения поведения носят security/fail-closed характер: malformed updates/
  callbacks отклоняются, protected control не выполняется, remote LLM
  private/DNS и oversized responses отклоняются, невалидный voice env scope
  требует повторного подтверждения, tasks в недоступных диалогах очищаются
  владельцем.
- Rollback кода возвращает предыдущие файлы из root-owned rollback-каталога,
  сохраняя новые БД; полное восстановление старого снимка — отдельная
  аварийная операция. `installed.json` не перезаписывается установщиком
  2.5.6.2.
