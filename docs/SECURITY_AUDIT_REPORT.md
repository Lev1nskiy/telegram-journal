# Telegram Journal — отчёт ночного security-аудита и усиления (2.5.6.1)

Дата: 2026-12-17.
Ветка: `opencode/security-hardening` (отдельная от `opencode/2.5.6.1`).
База: `2.5.6.1 RC`, коммит
`aaeae82b03f7459d23830505e24dd7257c3af161`.
Production: **не изменялся**; на VPS остаётся установленный `2.5.6.1 RC`
в статусе `INSTALLED_PENDING_LIVE_QA` (без `DEPLOYMENT_VERIFIED` и без
массовых уведомлений).

## 1. Объём и методология

Проведён практический аудит по OWASP ASVS/Top 10/API/LLM Top 10, MITRE
CWE, CVSS, NIST SSDF, CIS/Ubuntu, OpenSSF/SLSA и принципам Zero Trust,
Defense in Depth, Least Privilege, Secure by Default, Privacy by Design и
Fail Secure. Использовались:

- ручной разбор security-sensitive кода (авторизация, маршрутизация,
  callbacks, SQLite/криптография, файлы, Voice/Groq, Story/Vault, LLM,
  Broadcast, deployment/recovery);
- статический анализ: Bandit 1.9.4, Ruff 0.17.7 (`S`-правила), собственный
  AST/static gate `qa/security_gate_2561.py`, secrets-scan, проверка
  зависимостей и workflow;
- dependency audit: `pip-audit 2.10.1` по lock-файлам;
- динамические синтетические проверки: 61 новый security-тест + полный
  portable regression; adversarial whitespace/ReDoS-замеры; malformed
  Telegram payloads; cross-profile/callback/story/Vault проверки;
- read-only диагностика production VPS (без sudo, без записи).

Ограничения доказательности: Windows-прогон — только
`PORTABLE_FUNCTIONAL` (1460/1460 PASS); Linux native regression
(1494/1494 PASS), memory gates и lifecycle rehearsal PASS через CI на
точном чистом SHA ветки (Ubuntu 24.04, Python 3.12). Реальный Groq и
Telegram Live QA остаются `NOT_VERIFIED` до действий владельца; production
не изменялся.

### Проверенные области

| Область | Основные файлы | Результат |
|---|---|---|
| Telegram ingress/маршрутизация | `journal_runtime.py`, `journal_accounts.py`, `journal_access.py`, `journal_transport.py`, `bot_22_experimental.py` | 2 High исправлены |
| Callbacks/UI/Task Manager | `journal_ui.py`, `journal_commands.py`, `journal_renderer.py`, `journal_icons.py`, `memory_tasks.py`, `memory_context_v3.py` | 1 Medium + 1 Low исправлены |
| Архив/файлы/поиск | `dialog_archive.py`, `archive_media.py`, `archive_search.py`, `deep_search.py`, `deep_search_ui.py`, `search_index.py`, `search_providers.py`, `search_model.py`, `contact_directory.py` | подтверждённых P0/P1 нет; hardening проверок |
| Криптография/SQLite/секреты | `bot_22_experimental.py` (Store), `journal_storage.py`, `ops/backup_application.py`, `ops/release_files.py`, `ops/ci_evidence.py` | шифрование/ключи/пути проверены; ложные срабатывания классифицированы |
| LLM/Prompt Injection | `reminders_engine.py`, `reminders_llm.py`, `intelligence_*.py` | 1 Medium исправлен |
| Voice/Groq/attestation | `voice_asr.py`, `voice_runtime.py`, `voice_memory.py`, `voice_availability.py`, `ops/voice_attestation.py`, `ops/voice_real_qa.py` | privacy gates сохранены; 1 Medium (URL remote LLM) и attestation-инвариант проверены |
| Story Insights/Vault | `story_bridge.py`, `story_service.py`, `story_schedule.py`, `story_legal.py`, `tools/story_insights.py` | AES-GCM/owner/bot/consent/QR gates проверены |
| Broadcast/admin | `journal_broadcast.py`, `broadcast_admin.py`, `broadcast_audience.py`, `broadcast_automation.py`, `deployment_events.py` | admin-only/подписи/idempotency проверены; hardening malformed input |
| Deployment/CI | `tools/release_manifest.py`, `ops/install_255*.sh`, `ops/install_candidate.sh`, `ops/deployment_receipt_2511.py`, `.github/workflows/*` | 1 Medium Supply Chain исправлен; production не менялся |
| VPS/Ubuntu/systemd | read-only SSH/systemctl/ss/apt/free/df | 1 Medium residual `NOT_VERIFIED`; hardening drop-in подготовлен |

## 2. Найденные и устранённые проблемы

Полные поля каждой находки: [`SECURITY_FINDINGS.json`](SECURITY_FINDINGS.json).
Подтверждено и исправлено 8 проблем (2 High, 4 Medium, 2 Low); ещё 2
находки классифицированы как false positive после ручной проверки
(TJ-SEC-2026-003 — граница watermark/Task Clear, TJ-SEC-2026-010 — Bandit).

| ID | Критичность | Суть | Исправление | Регрессия |
|---|---|---|---|---|
| TJ-SEC-2026-001 | High (P1) | Чужое Business-сообщение с `/archive_off`/`/archive_delete` могло подавить pending ingress; `/archive_revoke` не проверял отправителя | owner-команды только из private-чата владельца; revoke только от собеседника своего Business-чата; проверка типов/ID | 3 runtime-теста |
| TJ-SEC-2026-002 | High (P1) | Некорректный update/callback (не-dict, bool/огромный ID, >512 KiB, глубокая вложенность) мог уронить polling/обработчик или зациклить батч | `valid_update`, signed-int/bounds, depth-limit `minimize`, per-update cap, безопасный cursor advance; guards в `Accounts`, `bot.handle`, callbacks | валидационная матрица + runtime-тесты |
| TJ-SEC-2026-003 | False positive (Reviewed) | Гипотеза: watermark очистки пропускал событие с timestamp == секунде очистки. Проверка показала: новое сообщение с новым mid в ту же секунду — документированный контракт (`clear_mass_256.py`), старый источник блокируется tombstone | Попытка `stamp <= watermark` откатана как ломающая Linux memory gate; сохранён контракт `stamp < watermark` + tombstone | 4 теста watermark/cleanup (same-second replay blocked) |
| TJ-SEC-2026-004 | Medium (P2) | Quadratic ReDoS на длинном whitespace в `memory_pragmatics` и `voice_intelligence` | anchored tail + ручной trim; lookbehind; замеры до/после | 3 performance-теста |
| TJ-SEC-2026-005 | Medium (P2) | Callback action/query с нецифровым `version/page/file`, non-dict message/from или non-str data вызывали исключения обработчиков | валидация типов/формата во всех callback handlers | 7 тестов |
| TJ-SEC-2026-006 | Low (P3) | Истёкшие `jm_tombstones`/`jm_feedback` не удалялись | cleanup в `TaskMemoryMixin.step(now)` | тест expired/active |
| TJ-SEC-2026-007 | Low (P3) | `ops/emergency_notify.py` наследовал proxy env для httpx с токеном | `trust_env=False` | статический тест |
| TJ-SEC-2026-008 | Medium (P2) | Плавающие теги Actions, persisted checkout credentials, fork-PR evidence job | все Actions на 40-hex SHA; `persist-credentials:false`; fork guard; новый security workflow/gate | workflow-тесты + static gate |
| TJ-SEC-2026-009 | Medium (P2) | Remote LLM URL проверял только `https://` (localhost/private IP/credentials/fragment) | публичный HTTPS host, без credentials/fragment, блок literal private/loopback/link-local/reserved IP | unit-тест URL |

## 3. Подтверждённые исправления (кратко)

- **Авторизация:** owner-команды архива не принимаются из Business-текста;
  `/archive_revoke` проверяет `from.id == chat.id`, не bot/Business-bot;
  `valid_connection` ограничивает длину cid и диапазон user_id.
- **Ingress:** `valid_update` проверяет типы/диапазоны Telegram-структур;
  malformed update не попадает в шифрованную очередь, cursor сдвигается;
  oversized/глубокие payloads отбрасываются; `minimize` сохраняет
  protected/ephemeral redaction.
- **Task Manager:** очистка задач сохраняет контракт `stamp < watermark` +
  tombstone (TJ-SEC-2026-003 — false positive: попытка `<=` отбрасывала
  новое одновременное сообщение и уронила Linux memory gate); expired
  tombstones/feedback удаляются; очереди/доставки не меняются.
- **ReDoS:** устранены квадратичные regex-пути; adversarial 6000-символьный
  whitespace больше не даёт секундных задержек.
- **Callbacks:** невалидные action/query безопасно отклоняются без
  исключений и без мутации состояния.
- **Supply Chain:** все workflow закреплены на SHA, read-only permissions,
  checkout без сохранения credentials, fork PR не попадает в evidence job;
  добавлен постоянный Security Gate.
- **Remote LLM:** endpoint ограничен публичным HTTPS без credentials/
  fragment/private IP; внешний LLM по-прежнему отключён по умолчанию.
- **Attestation v2:** календарный TTL не возвращён; подтверждение остаётся
  событийным, fail-closed при смене policy/model/language/scope/лимитов.

## 4. Проверки и фактические результаты

- **Security Regression Suite:** 61 тест (`qa/test_security_regression_2561.py`)
  — PASS (0 fail/error/skip) на Windows portable.
- **Полный portable regression:** 1460 тестов (1399 существующих + 61 новый)
  — PASS (0 fail/error/skip); точный отчёт сохраняется в `SECURITY_QA_REPORT.md`.
- **Static Security Gate:** `qa/security_gate_2561.py` — PASS:
  workflows pinned/read-only PASS; AST dangerous primitives PASS;
  secrets scan PASS; dependency pins PASS (44 записи); hardening profile PASS.
- **Bandit:** High=0; Medium=20 (все проверены вручную: B608 фиксированные
  SQL-условия с `?`, B310 константные HTTPS/или проверенный redirect policy,
  B103 chmod 0755 для каталогов/venv); Low — информационные (subprocess в
  ops/tools без shell, assert в tools, random jitter).
- **pip-audit:** известных уязвимостей в lock-файлах не найдено
  (проверено локально; CI повторяет `pip-audit` в security workflow).
- **ReDoS-замеры:** до исправления 6000 пробелов + `x`: `exclusion` ~1.2 с,
  `decide` ~3.6 с, `summarize` ~0.9 с (Windows, холодный/разогретый); после —
  единицы миллисекунд, порог теста <0.25/1.0 с пройден.
- **Manifest:** `python tools/release_manifest.py verify --archive --root .`
  — PASS после генерации `SHA256SUMS` из Git-дерева (см. QA-отчёт).
- **Linux native regression/memory/lifecycle:** PASS на точном чистом SHA
  ветки через GitHub Actions (Ubuntu 24.04, Python 3.12): native regression
  1494/1494 (0 fail/errors/skip, `working_tree_dirty=false`), memory gates
  PASS, lifecycle rehearsal PASS; artifacts привязаны к `GITHUB_SHA`.
  Windows-прогон остаётся `PORTABLE_FUNCTIONAL` и не подменяет Linux.
- **SBOM:** `docs/SBOM_2561.cdx.json` (CycloneDX 1.5, 47 компонентов).

## 5. Остаточные риски и ограничения

1. **Production systemd hardening** (TJ-SEC-2026-011): действующий unit
   имеет базовые ограничения, но `CapabilityBoundingSet` не ограничен,
   отсутствуют ProtectKernel*/ControlGroups/RestrictSUIDSGID/LockPersonality/
   RestrictRealtime/RestrictAddressFamilies/MemoryMax/TasksMax. Подготовлен
   `ops/telegram-journal-hardened.conf`; не применён. Нужна Linux
   lifecycle-репетиция и решение владельца.
2. **Внешние условия Groq** (TJ-SEC-2026-012): ZDR/Free Plan/отсутствие
   оплаты не имеют официального API и остаются подтверждением владельца;
   автоматически проверяются `/models` и rate-limit заголовки; fail-closed
   latch при `x-ratelimit-limit-requests > 100`.
3. **Глобальная квота профилей** (TJ-SEC-2026-013): лимит на число
   регистраций/ключей не введён (изменение продуктовой модели без
   решения владельца); MediaBudget/inbox/queues/Telegram rate limits
   снижают риск; нужен мониторинг диска/health.
4. **Права production-каталогов** (TJ-SEC-2026-014): `/etc/telegram-journal`
   и `/opt/telegram-journal/app` недоступны journaladmin без sudo; проверка
   не выполнялась, production не менялся. План read-only проверки — в
   инфраструктурном отчёте.
5. **Live QA** (TJ-SEC-2026-015): Linux native regression (1494/1494),
   memory и lifecycle PASS через CI на точном SHA; реальный Telegram Live
   QA V01–V08 + TMSC-1..6 и реальный Groq ASR остаются `NOT_VERIFIED` до
   действий владельца; `DEPLOYMENT_VERIFIED` не создавался.
6. **Root-компрометация VPS** не предотвращается шифрованием внутри
   приложения (ключи и процесс доступны root); age-backup и root-owned
   paths снижают риск, но не заменяют защиту VPS.
7. **Юридические вопросы** (152-ФЗ, трансграничная передача Groq, сроки
   хранения/резервные копии, Story consent) требуют отдельной юридической
   оценки; технический аудит не является юридическим заключением.

## 6. Артефакты

- [краткий итог](SECURITY_EXECUTIVE_SUMMARY.md)
- [модель угроз](THREAT_MODEL.md)
- [реестр находок](SECURITY_FINDINGS.json)
- [исправления](SECURITY_REMEDIATION_REPORT.md)
- [QA-отчёт](SECURITY_QA_REPORT.md)
- [инфраструктура](SECURITY_INFRASTRUCTURE_REPORT.md)
- [план нулевой стоимости](SECURITY_COST_ZERO_PLAN.md)
- [приватность](SECURITY_PRIVACY_REPORT.md)
- [реагирование](SECURITY_INCIDENT_RESPONSE.md)
- [матрица покрытия](SECURITY_COVERAGE_MATRIX.md)
- [SBOM](SBOM_2561.cdx.json)
- код: `qa/test_security_regression_2561.py`, `qa/security_gate_2561.py`,
  `.github/workflows/security-gate-2561.yml`,
  `ops/telegram-journal-hardened.conf`.
