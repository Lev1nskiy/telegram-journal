# Telegram Journal 2.5.6.2 RC — Phase II security audit report

Дата: 2026-12-17. Ветка: `opencode/security-hardening-phase2`.
Baseline Phase II: `d06218ba018ec793213e1df9821548c60222b0e4` (Phase I);
production baseline: `2.5.6.1 RC`, `aaeae82b03f7459d23830505e24dd7257c3af161`.
Production **не изменялся**; установка, SSH/firewall/sudoers/ключи,
Ubuntu-обновления и systemd hardening не выполнялись.

## 1. Методология и объём

Проведён независимый повторный аудит по OWASP ASVS/Top 10/API/LLM, MITRE CWE,
STRIDE, CVSS, NIST SSDF, CIS/Ubuntu и принципам Zero Trust/Defense in Depth/
Least Privilege/Privacy by Design/Fail Secure. Использованы:

- ручной разбор security-sensitive кода и diff Phase I;
- независимые read-only субаудиты (authorization/isolation/data paths и
  LLM/network/voice/CI paths);
- статический анализ: Bandit 1.9.4, собственный AST/Security Gate 2.0,
  secrets scan, workflow static checks, SBOM CycloneDX 1.5;
- dependency audit: pip-audit 2.10.1 по lock-файлам;
- синтетические динамические тесты: 1622 новых Phase II сценария + 61 Phase I;
- read-only диагностика production VPS (без sudo/записи);
- проверка Linux CI: native regression, memory, lifecycle, flaky30,
  performance на точном SHA.

Границы: Windows-прогон даёт только `PORTABLE_FUNCTIONAL`; реальный
Telegram/Groq Live QA, production root/systemd hardening и внешние Groq
ZDR/Free/биллинг остаются `NOT_VERIFIED` (см. residual risks).

## 2. Независимая перепроверка Phase I (`TJ-SEC-2026-001..015`)

| ID | Перепроверка Phase II |
|---|---|
| 001 | Подтверждено исправление; owner-команды только private owner, revoke только counterparty; residual — усечённый owner-only parse лишних аргументов не privilege bypass |
| 002 | Исправление сохранено; Phase II нашёл смешанные envelopes и redacted control inconsistency (016/017) и закрыл их |
| 003 | False positive подтверждён: same-second new message — документированный контракт, old source блокируется tombstone; `<=` откатан после Linux memory gate |
| 004 | ReDoS-исправления присутствуют; long-whitespace тесты Phase II PASS |
| 005 | Валидация callbacks подтверждена; F5 cross-admin и F1 control закрыты отдельно (016/020) |
| 006 | Очистка expired tombstones/feedback присутствует; тесты PASS |
| 007 | `emergency_notify` trust_env=False присутствует; расширено на sync urllib (022) |
| 008 | Workflow pins/read-only сохранены; добавлен Gate 2.0; обнаружен пропуск dependency options в Gate (024) — исправлен |
| 009 | Phase I проверка literal URL была неполной: закрыты DNS/private/pinning, streaming body limit и UDS traversal (018) |
| 010 | Bandit false-positive классификация подтверждена; Phase II разобрал 140 текущих предупреждений индивидуально + 1 историческое устранённое B310 (141 запись triage) |
| 011–015 | Инфраструктурные/live-ограничения перепроверены; production не изменялся; Linux CI проверен на точном SHA; Live QA/root/systemd остаются `NOT_VERIFIED` |

## 3. Новые находки Phase II

Полные поля и CWE/CVSS-оценки — в
[`SECURITY_PHASE2_FINDINGS.json`](SECURITY_PHASE2_FINDINGS.json).

| ID | Критичность | Суть | Исправление |
|---|---|---|---|
| TJ-SEC-2026-016 | High (P1) | redacted/protected direct `/version`/`/help`/`/runtime_status` ронял `schedule` → fatal 500 и остановку runtime | `minimize` до вычисления control/owner/lane; `ControlPlane.enqueue` отклоняет malformed row; `schedule` изолирует ошибки |
| TJ-SEC-2026-017 | Medium (P2) | смешанный update (message+callback/business) давал разный owner в ingest/route/handlers | `valid_update` отклоняет >1 event key до шифрования/маршрутизации |
| TJ-SEC-2026-018 | Medium (P2) | remote LLM: DNS/private SSRF, unbounded response, UDS `..` traversal | connection-time DNS public check + pinned backend; streaming `max_response_bytes`; строгий UDS path |
| TJ-SEC-2026-019 | Medium (P2) | Voice breaker оставался `HALF_OPEN` после QUOTA/REJECTED/non-provider, job spins | non-provider probe освобождается `record_success`; unexpected exception — `record_failure`; отдельные latches сохранены |
| TJ-SEC-2026-020 | Medium (P2) | Broadcast admin B мог читать/подтверждать/отменять кампании admin A | `get` проверяет owner (0 — системные announcements); listing фильтрует чужие кампании |
| TJ-SEC-2026-021 | Medium (P2) | `clear_all_tasks` пропускал задачи disabled/cid-mismatched диалогов; SELECT до write transaction | очистка всех active-status rows owner; `BEGIN IMMEDIATE` до чтения; tombstone/discard delivery сохранены |
| TJ-SEC-2026-022 | Low (P3) | sync `archive_media`/`bot.telegram` использовали ambient proxy/redirect/unbounded response с Bot token | `hardened_opener` (ProxyHandler({}), NoRedirect), bounded response, sync API использует его |
| TJ-SEC-2026-023 | Low (P3) | policy v2 env с пустым scope пропускал scope binding | `VoiceConfig.environment` fail-closed → legacy policy review; CLI scope binding сохранён |
| TJ-SEC-2026-024 | Low (P3) | Security Gate игнорировал `-` options (`--extra-index-url` и др.) в lock-файлах | разрешён только локальный `-r requirements*.lock`, остальные options → finding |
| TJ-SEC-2026-025 | Low (P3) | edge crashes: non-str `injection_flags`, int text в archive, negative/non-finite `MediaBudget.claim`, non-dict notifier JSON | типовые guard clauses и sanitized error mapping; регрессии добавлены |

## 4. Проверенные области без подтверждённых P0/P1

- **Изоляция профилей**: `Accounts.private_sender/callback_sender`,
  `Store.index` HMAC scope owner/profile, отдельные SQLite/ключи, callback
  owner/chat/bot/revision, revoke lifecycle.
- **SQLite/файлы/медиа**: параметризованные SQL (B608 разобраны), Fernet
  at-rest, tamper fail-closed, CSV formula neutralization, multipart/path
  guards, media budget, backup snapshot/verify key.
- **Task Manager/Reminders**: tombstone/watermark contract, bulk/cleanup
  revalidation, clear transaction, migration idempotency; Phase II f6 tests.
- **Voice/Groq**: policy v2 fail-closed, free caps clamping, key hygiene,
  streaming response limits, retries/breaker, no temp audio; Phase II RR34.
- **LLM**: strict schema/quote validation, allow-listed payload without IDs/
  secrets, external disabled default, consent+key, DNS pinning and bounded
  response; prompt injection cannot override deterministic exclusions.
- **Story/Vault**: AES-GCM AAD owner/bot, consent versions/SHA, QR-only,
  owner/bot checks, revocation/logout, escaping, no LLM/backup leak.
- **Broadcast**: admin allowlist, preview digest/revision, idempotent ledger,
  audience eligibility, signed deployment events; F5 owner separation fixed.
- **CI/Supply Chain**: все 38+ workflows на 40-hex SHA, `contents: read`,
  `persist-credentials:false`, no `pull_request_target`, fork guard; Gate 2.0
  fast/release/deep checks; SBOM 47 components.
- **Logging/secrets**: no direct secret/message logging; synthetic secret scan
  PASS; no real tokens/DB/keys committed.

## 5. Bandit и секреты

Bandit 1.9.4 (root+ops+tools, qa исключён): High **0**, Medium **19**, Low
**121** (всего 140). Phase I имел 134 (20 Medium); один B310 удалён заменой
raw `urlopen` в `bot.telegram` на hardened opener, а `tools/build_security_kit_2562.py`
добавил 7 Low (B404/B603/B607). Все 134 Phase I и 140 текущих предупреждений
(141 запись triage) разобраны поштучно в
[`SECURITY_PHASE2_BANDIT_TRIAGE.md`](SECURITY_PHASE2_BANDIT_TRIAGE.md) и
[`SECURITY_PHASE2_BANDIT_TRIAGE.json`](SECURITY_PHASE2_BANDIT_TRIAGE.json):
49 `FALSE_POSITIVE`, 91 `ACCEPTABLE_WITH_DOCUMENTED_REASON`, 1
`DEFENSE_IN_DEPTH_IMPROVEMENT` (исторический B310, устранённый в Phase II), 0
`CONFIRMED_VULNERABILITY`; `nosec`/отключения правил не добавлялись.
`pip-audit` известных уязвимостей не выявил; секретов в дереве/комплекте нет.

## 6. Остаточные риски

См. [SECURITY_PHASE2_RESIDUAL_RISKS.md](SECURITY_PHASE2_RESIDUAL_RISKS.md):
production systemd hardening не применён, root-права production-каталогов не
проверены, Groq ZDR/Free/биллинг подтверждает владелец, Live QA/Story Live не
выполнялись, глобальная квота профилей не вводилась без решения владельца,
runtime `requirements.lock` не имеет `--hash`, поиск/ONNX performance требует
модельных ассетов, root VPS не защищён от самого себя, юридические вопросы
требуют отдельной оценки.

## 7. Статус

`SECURITY_AUDIT_COMPLETE`, `SECURITY_COVERAGE_VERIFIED` (по представленной
матрице), `SECURITY_REGRESSION_PASS` (локально 1622 Phase II + 61 Phase I;
Windows portable 3083/3083), `INFRASTRUCTURE_SECURITY_REVIEW_COMPLETE`
(read-only; production-изменения не выполнялись), `LINUX_CI_PASS` — статус
финальных Linux gate'ов (regression, memory, lifecycle, Security Gate 2.0,
flaky30, performance) фиксируется в `evidence.json` на точном SHA; комплект не
собирается без PASS каждого обязательного gate, `RELEASE_KIT_VERIFIED` — см.
отчёт/`verify_kit.py`, `READY_TO_DEPLOY` — техническая готовность комплекта;
`DEPLOYMENT_VERIFIED` не присваивался, production не изменён, `live_qa` и
`root/systemd` проверки остаются `NOT_VERIFIED`.
