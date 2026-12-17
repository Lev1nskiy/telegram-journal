# Phase II — матрица покрытия безопасности (2.5.6.2 RC)

Дата: 2026-12-17. Ветка: `opencode/security-hardening-phase2`. Методологии:
CWE, STRIDE, OWASP ASVS/Top 10/API/LLM, NIST SSDF. Статусы: PASS (проверено
тестами/анализом), FIXED (найдено и исправлено), NOT_VERIFIED (нельзя
подтвердить в текущем объёме), FALSE_POSITIVE.

## 1. Покрытие по направлениям Phase II

Фактическое число сценариев в `qa/security_phase2_cases.py` (на момент
подготовки — 1622; пересчитывается `qa/security_gate_2562.py --level deep`):
авторизация/изоляция 216; Telegram ingress 178; SQLite/целостность 138;
Task Manager/память 156; файлы/медиа 78; Voice/ASR 130; LLM/сеть 134;
Story/Vault 146; секреты/приватность/логи 92; Supply Chain/CI 89;
конкурентность/отказоустойчивость 105; ресурсные лимиты 65;
backup/migration/rollback 73; Phase II regression findings 24. Итого с
Phase I (61) — 1683 уникальных security-сценария.

| Компонент / граница | Угрозы (STRIDE/CWE) | Механизм защиты | Тесты/доказательства | Результат | Непроверенное / остаточный риск | Действие |
|---|---|---|---|---|---|---|
| Telegram ingress / update envelope | Spoofing/Tampering/DoS, CWE-20/248/863/400 | `valid_update` типы/диапазоны/один event key; `minimize` depth/redaction; 512 KiB cap; cursor; protected ephemeral redaction | Phase II telegram_ingress 178 + Phase I InputValidation/LiveIngress; F1/F2 regressions | PASS/FIXED (016/017) | Реальный Telegram Live QA | Владелец после установки |
| Routing / accounts / Business | Spoofing/Elevation, CWE-862/441 | `private_sender`/`callback_sender`, `valid_connection`, owner lock, private owner archive commands, counterparty revoke | auth_isolation 216 + LiveIngress; revalidation 001 | PASS/FIXED | Реальные Business connections | Live QA |
| UI/callbacks | Tampering/Elevation, CWE-20/863 | owner/chat/bot/message revision, typed data, numeric regex, `allowed()` access recheck | Callback/Phase II matrices; Phase I 61 | PASS/FIXED (005/017) | UI rendering in real clients | Live QA |
| Task Manager/clear/reminders | Tampering/Repudiation, CWE-862/362/672/400 | owner/chat/cid/deadline/access, tombstones/watermark `stamp < watermark`, `BEGIN IMMEDIATE` clear all active rows owner, expired cleanup | TaskState/TMSC/clear_mass/clear_scenarios; Phase II task 156 + f6 | PASS/FIXED (003 FP, 021) | Same-second boundary documented; NLP quality separate | Мониторинг |
| SQLite/криптография/ключи | Info disclosure/Tampering, CWE-311/345/89 | Fernet/AES-GCM AEAD, HMAC scope, wrong-key/tamper fail-closed, parameterized SQL, backup key validation | SQLite 138; Phase I Storage/Backup; Bandit B608 review | PASS | Root VPS can read live keys/process | Защита VPS |
| Files/media/export | Tampering/Info, CWE-22/400/601/1236 | path segment regex, NoRedirect + ProxyHandler({}), 20 MiB fetch / 4 MiB sync response, multipart filename/suffix, CSV formula guard, media budget | files_media 78 + Phase I tests; F4 regressions | PASS/FIXED (022) | Реальные вложения | Live QA |
| Voice/Groq | DoS/Privacy/Info, CWE-400/345/691 | policy v2 scope binding, fail-closed env scope, free caps clamp, retry/breaker, one half-open probe release, bounded response, no key logs/temp audio | voice_asr 130 + RR34 + Phase I 629 voice | PASS/FIXED (019/023) | Groq ZDR/Free/billing console | Владелец подтверждает |
| LLM/SSRF/prompt injection | Info/Tampering/DoS, CWE-918/400/22/1426/1427 | strict schema/quote allowlist, public payload allowlist, disabled default + consent/key, DNS all-address global check + pinned connection, bounded stream, strict UDS | llm_network 134 + F3 regressions + Phase I LLM tests | PASS/FIXED (018) + 009 residual closed | Реальный remote LLM не проверялся (disabled) | При отдельном consent |
| Story Insights/Vault | Info/Tampering/Elevation, CWE-311/345/863 | AES-GCM AAD owner/bot, HMAC keys, consent versions/SHA, owner/sender/private checks, QR-only, revoke/logout, escaping, no LLM/backup | story_vault 146 + Phase I story/legal/notice tests | PASS | Реальный QR/Live QA, 2FA не поддерживается | Владелец после юр. оценки |
| Broadcast/admin | Elevation/Repudiation, CWE-863/284 | admin allowlist, owner-bound manual campaigns (`owner in (0,owner)`), preview digest/revision, idempotent ledger, signed deployment events, listing filtering | supply/phase2 F5 8 tests + broadcast suites | PASS/FIXED (020) | Реальная массовая отправка не проводится | Только по решению владельца |
| Secrets/privacy/logs | Info disclosure, CWE-532/200 | no secret/message logging, synthetic secret scan, safe error mapping, health aggregate only, no key/token in repo | secrets_privacy 92 + Security Gate secret scan + repository file check | PASS | Root/ops metadata access | Least privilege |
| Supply Chain/CI | Tampering/Supply chain, CWE-829/1357 | lock pins, SBOM, pip-audit, AST gate, all Actions 40-hex SHA, read-only permissions, persist-credentials false, fork guard, dependency option reject, no nosec | supply_chain 89 + static gate + Bandit triage 140 (141 запись) | PASS/FIXED (024) | runtime requirements.lock without hashes; owner actions GitHub branch protection | Отдельное решение |
| Concurrency/fault | Tampering/DoS, CWE-362/400/703 | ProfileLock/WorkTimeout, event-driven ingress wait, thread-safe metrics/budget, transaction locks, bounded queues, recovery/idempotency | concurrency_fault 105 + flaky30 + lifecycle | PASS | Long multi-day soak not run | Наблюдение |
| Resource limits/performance | DoS, CWE-400/770 | Config bounds, inbox/media/queue/task caps, senders/workers limits, memory bounds in systemd profile; baseline/candidate synthetic comparison | resource_limits 65 + performance workflow + lifecycle metrics | PASS (synthetic) | Production capacity/1000+ users, ONNX search latency | Мониторинг/отдельный benchmark |
| Backup/migration/rollback | Tampering/Integrity, CWE-345/22/362 | issue: age encrypted backup before stop, SQLite backup API + integrity + key verify, manifest/Git blobs, additive idempotent migrations, rollback guard UNKNOWN, code rollback preserves DB | backup_migration 73 + lifecycle 2.5.6.2 (install/backup/restore/migration/rollback/reinstall) + kit verify | PASS | Production live backup decrypt/restore owner-side; installed.json baseline preserved | Владелец после установки |
| Systemd/VPS/Ubuntu | Elevation/Info, CWE-250/732 | read-only диagnostics: UFW/fail2ban/unattended-upgrades/AppArmor active, SSH drop-in no root/password, only 22/local DNS, journal user, ProtectSystem/ProtectHome/PrivateTmp/NoNewPrivileges/UMask; prepared hardened drop-in with memory bounds | read-only VPS diagnostics + systemd report; lifecycle rehearsal | PASS (review) / NOT_VERIFIED (prod hardening, root perms, 16 updates) | Drop-in not applied; /etc root-only; 16 noble-updates pending | Отдельное разрешение владельца |
| Privacy/legal | Privacy by Design | data minimization, consent, retention, deletion, separate Vault, no LLM/backup leak, no de-anonymization; user facing announcement checked | privacy report + Phase I privacy tests | PASS (technical) / NOT_VERIFIED (legal) | 152-ФЗ/трансграничная Groq/backup retention/Story legal | Юрист/владелец |

## 2. Сводка

- Security-сценариев всего: **1683** (Phase II 1622 + Phase I 61), цель ≥1400
  перекрыта; все категории непустые, дублей имён нет (проверяется Gate deep).
- Новые подтверждённые и исправленные: **10** (1 High, 5 Medium, 4 Low);
  всего исправлено 18; false positive 2; `NOT_VERIFIED` 5.
- Bandit: 140 текущих предупреждений + 1 историческое устранённое B310
  (141 запись triage) разобраны (0 High, 19 Medium текущих, 121 Low),
  `nosec` отсутствует; pip-audit — без известных уязвимостей.
- Production не изменялся; `DEPLOYMENT_VERIFIED` не создавался.
- Статус `SECURITY_COVERAGE_VERIFIED` присвоен для представленных компонентов
  и границ; `NOT_VERIFIED` и остаточные риски перечислены явно.
