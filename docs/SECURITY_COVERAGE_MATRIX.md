# Матрица покрытия security-аудита (2.5.6.1)

Дата: 2026-12-17. Ветка: `opencode/security-hardening`.
Статусы: PASS = проверено тестами/анализом; FIXED = найдено и исправлено;
NOT_VERIFIED = нельзя подтвердить в текущем окружении/объёме.

| Компонент | Проверенные файлы | Категории | Методы | Результат | Находки/исправления | Непроверенные области |
|---|---|---|---|---|---|---|
| Telegram ingress | `journal_runtime.py`, `journal_accounts.py`, `control_plane.py`, `bot_22_experimental.py` | auth, validation, DoS, replay, isolation | code review, runtime tests, malformed matrix, oversized/nested tests | PASS / FIXED | TJ-SEC-2026-001/002 | реальный Telegram API (Live QA), Linux load |
| Telegram API/transport | `journal_transport.py`, `archive_media.py`, `bot_22_experimental.py` | TLS, redirect, size, SSRF, rate limits | code review, unit tests, file path/multipart tests | PASS | — | сетевые сбои на production, реальный Groq |
| Commands/callbacks/UI | `journal_commands.py`, `journal_ui.py`, `journal_renderer.py`, `journal_diff.py`, `journal_icons.py`, `deep_search.py`, `story_bridge.py` | authZ, XSS/HTML, input validation, stale state | code review, callback matrix, escaping/pagination tests | PASS / FIXED | TJ-SEC-2026-002/005 | реальный рендер клиентов (Live QA) |
| Архив/экспорт/медиа | `dialog_archive.py`, `archive_media.py`, `journal_storage.py`, `archive_search.py` | path traversal, access re-check, retention, CSV/zip, quota, file size | tests: plaintext-at-rest, CSV, multipart, budget; existing archive tests | PASS | — | реальные вложения пользователей |
| Поиск/Deep Search | `search_index.py`, `search_providers.py`, `archive_search.py`, `deep_search_ui.py`, `search_model.py`, `search_reranker.py` | scope/IDOR, encrypted index, HMAC, model integrity, resource limits | code review, existing search tests, tamper/access checks | PASS | — | ONNX модель каталог на production не проверялся install-путём |
| SQLite/криптография/секреты | `bot_22_experimental.py` Store, `story_bridge.py`, `ops/voice_attestation.py`, `ops/backup_application.py` | encryption, AEAD, key mgmt, tamper, secret hygiene, backup | code review, tamper/wrong-key tests, secret regex, SBOM | PASS | — | root VPS доступ, WAL forensic на реальной БД |
| Task Manager/Reminders/Memory | `memory_tasks.py`, `journal_memory.py`, `memory_eligibility.py`, `memory_pragmatics.py`, `memory_context_v3.py`, `memory_v5.py`, `memory_multitask.py`, `reminders_engine.py`, `reminders_llm.py` | IDOR, state consistency, anti-resurrection, prompt injection, ReDoS | TMSC/clear/reminders/security tests, ReDoS timing, LLM contracts | PASS / FIXED | TJ-SEC-2026-004/005/006/009; TJ-SEC-2026-003 reviewed FALSE_POSITIVE | качество NLP на новых реальных корпусах, remote LLM реальный провайдер |
| Voice/Groq | `voice_asr.py`, `voice_runtime.py`, `voice_memory.py`, `voice_availability.py`, `ops/voice_attestation.py`, `ops/voice_real_qa.py` | privacy gates, attestation fail-closed, quota, circuit breaker, file validation, isolation | 629 voice tests + security attestation/config tests; code review | PASS (synthetic) | — | реальный Groq ASR/WER/ZDR console (владелец) |
| Story Insights/Vault | `story_bridge.py`, `story_service.py`, `story_schedule.py`, `story_legal.py`, `tools/story_insights.py`, `ops/story_*` | QR auth, consent, session/logout, AEAD isolation, privacy | existing story/legal tests + new Vault/notice/callback tests | PASS | — | реальный QR/Live QA, 2FA-аккаунты (намеренно не поддерживаются) |
| Broadcast/admin | `journal_broadcast.py`, `broadcast_admin.py`, `broadcast_audience.py`, `broadcast_automation.py`, `deployment_events.py` | admin authZ, CSRF/callback, idempotency, audience privacy, signed events | existing broadcast tests + new admin/malformed/entity/audience/Ed25519 tests | PASS / FIXED | TJ-SEC-2026-008 (CI) | реальная массовая отправка запрещена, Live broadcast QA |
| Deployment/rollback/receipt | `ops/release_files.py`, `ops/install_*.sh`, `ops/backup_application.py`, `ops/migrate_*.py`, `ops/deployment_receipt_2511.py`, `tools/release_manifest.py` | path traversal/symlink, root trust, checksum, backup/rollback, provenance | code review, release path/backup tests, manifest verify, existing lifecycle tests | PASS (unit + hosted Linux lifecycle) / NOT_VERIFIED (production root) | — | production deploy/root-права не проверялись; production не изменялся |
| LLM/Intelligence | `intelligence_*.py`, `reminders_llm.py`, `journal_classifier.py`, `language_understanding_v4.py` | prompt injection, schema validation, SSRF, external disabled default, model integrity | contracts/security tests, code review | PASS / FIXED | TJ-SEC-2026-009 | реальный локальный/remote LLM прогон (не включён) |
| Recovery/concurrency | `journal_runtime.py`, `ingress_recovery.py`, `runtime_safety.py`, `search_runtime.py` | bounded work, locks, UNKNOWN delivery, recovery, races | existing concurrency/recovery/incident tests + new ingress tests | PASS | TJ-SEC-2026-001/002/003 | Linux long soak/cgroup |
| Files/temp/backup | `ops/backup_application.py`, `ops/ci_evidence.py`, `archive_media.py`, `journal_transport.py`, `story_service.py` | temp files, perms, symlink, size, age encryption, artifact download | code review, backup tests, path tests, security gate | PASS | TJ-SEC-2026-007 | root backup/decrypt-restore на VPS |
| GitHub Actions/CI | `.github/workflows/*.yml`, `qa/security_gate_2561.py`, `qa/test_security_regression_2561.py` | supply chain, permissions, secrets, fork PR, artifact integrity | static gate, YAML parse, workflow tests, Linux CI on exact SHA | PASS / FIXED | TJ-SEC-2026-008 | branch protection/required checks — вне объёма аудита |
| VPS/Ubuntu/SSH/systemd | read-only SSH diagnostics, `ops/telegram-journal-hardened.conf` | CIS baseline, least privilege, exposure, updates, service hardening | `systemctl show`, `ss`, `apt list`, config review, risk plan | PASS (read-only) / NOT_VERIFIED (root files, hardening not applied) | TJ-SEC-2026-011/014 | права `/etc`/`/opt`, применение drop-in, обновления |
| Privacy/lifecycle | docs, code, `/privacy`/`/consent`, `PRIVACY.md`, Story legal docs | data minimization, consent, retention, deletion, recipients | code/document consistency review, security privacy tests | PASS (technical) / legal NOT_VERIFIED | — | юридическая оценка 152-ФЗ/трансграничной передачи/backup retention |
| Testing/fuzzing | `qa/test_security_regression_2561.py`, existing 1399 tests, adversarial timing, malformed payload matrix | regression, fuzzing, DoS, invariants | unittest, deterministic malformed arrays, timing checks, Linux native CI | PASS (Windows portable 1460/1460 + Linux native 1494/1494) | — | Hypothesis/coverage fuzzing (рекомендуется следующим шагом) |

## Сводка покрытия

- Проверено Python-файлов: 354 (73 root + 53 `ops` + 41 `tools` + 187 `qa`,
  включая новые `qa/test_security_regression_2561.py` и
  `qa/security_gate_2561.py`), 35 workflow-файлов, shell-установщики,
  systemd unit/drop-ins, production read-only диагностика.
- Новых security-тестов: **61**; Windows portable regression: **1460/1460
  PASS**; Linux native regression: **1494/1494 PASS**; Linux memory gates и
  lifecycle rehearsal: **PASS**; security gate: **5/5 PASS**; Bandit High=0;
  pip-audit известных уязвимостей не выявил; секреты в репозитории не
  найдены.
- Production не изменялся; `DEPLOYMENT_VERIFIED` не создавался; массовые
  уведомления не отправлялись.
