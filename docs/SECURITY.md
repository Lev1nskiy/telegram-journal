# Security 2.5.7.1 RC — Search Intelligence & Reliability Hotfix

- Ветка `opencode/2.5.7.1`; поверх 2.5.7 RC (`a805021…`) / production baseline 2.5.6.2 (`0774083…`).
- Security Gate 2.0: `qa/security_gate_2571.py` (fast/release/deep); 197 новых сценариев 2.5.7.1 + 1683 прежних + 16 тестов 2.5.7 сохранены; отчёт [SECURITY_REGRESSION_REPORT.md](SECURITY_REGRESSION_REPORT.md), [SECURITY_GATE_REPORT.md](SECURITY_GATE_REPORT.md), SBOM [SBOM_2571.cdx.json](SBOM_2571.cdx.json).
- Ключевые инварианты: owner/scope/access до расшифрования и ранжирования; hard-veto gate; отсутствие сети/logging/plaintext-кэша в gate; bounded входы/пулы; новые сценарии покрывают inter-account isolation, отзыв доступа, удаление старых embeddings, malformed/oversized/Unicode/ReDoS/SQLi/path traversal/prompt injection, model/registry tamper, resource exhaustion.
- Прежние Phase I/II проверки и privacy/voice/archive гарантии сохранены. Остаточные риски: production root/systemd hardening, UFW/AppArmor детали и real ASR — NOT_VERIFIED.

# Дополнение 2.5.7 RC: Intelligence & Reliability Security (2026-12-17)

Ветка `opencode/2.5.7` от baseline `2.5.6.2 RC`
(`0774083d7dea492fcc6c256dae2855ca7dc066a4`). Production не изменялся;
`installed.json` и `DEPLOYMENT_VERIFIED` не затрагивались.

- **Новые компоненты:** `memory_intent_v2.py`/`memory_typo.py`/`search_intent.py`
  не имеют сети, логирования, файловых/БД-операций, ограничены по длине и
  сложности; `search_intent` не ослабляет `allowed`/`allowed_scope`/`matches`
  и exact-режим; feedback хранит только зашифрованный `owner/chat/cid/body_key`
  в пределах scope без plaintext/глобального обучения; контекст/PR27 сохраняют
  owner/chat/cid, consent boundary `since_cid/since_message_id`, статусы
  подключения и skip/limit diagnostics; voice сохраняет attestation policy v2,
  privacy-гейты и circuit breaker.
- **Security Gate 2.0 2.5.7:** `qa/security_gate_257.py` (fast/release/deep)
  расширяет `security_gate_2562`/`2561` статическими и release/deep проверками
  новых компонентов, SBOM `docs/SBOM_257.cdx.json` (CycloneDX 1.5, 48
  компонентов, provenance локальной MIT E5-модели), требуемым набором 30
  отчётов и findings/coverage register; workflows `security-gate-257.yml`
  (fast/release/deep, pinned actions, `contents: read`, `persist-credentials:
  false`, `pip-audit`, Bandit rescan) и `rc257.yml`.
- **Регрессии:** сохранены 1683 прежних security-сценария Phase I/II без
  отключения/ослабления; добавлены `qa/test_security_257.py` (12 тестов:
  ReDoS/длинные входы, feedback privacy/scope/restart/redelivery, search
  access-фильтры, voice fixture/malformed OGG, отсутствие сети/логов/файлов в
  новых NLP-модулях) и `qa/test_security_gate_257.py` (4 теста gate/verifier).
  Windows portable regression — в `docs/FULL_QA_REPORT.md`; Linux CI на точном
  SHA — в `evidence.json` комплекта.
- **Проверки/ограничения:** `NOT_VERIFIED` до действий владельца — реальный
  Groq ASR Live QA, production Live QA/root/systemd hardening, 24-часовое
  наблюдение, Workspace sync. Полные отчёты:
  [SECURITY_REGRESSION_REPORT.md](SECURITY_REGRESSION_REPORT.md),
  [SECURITY_COVERAGE_MATRIX.md](SECURITY_COVERAGE_MATRIX.md),
  [SECURITY_FINDINGS.json](SECURITY_FINDINGS.json),
  [RELEASE_257_TECHNICAL_REPORT.md](RELEASE_257_TECHNICAL_REPORT.md).

# Дополнение 2.5.6.2: Phase II security-hardening (2026-12-17)

Проведён Phase II аудит ветки `opencode/security-hardening-phase2` от Phase I
`d06218ba018ec793213e1df9821548c60222b0e4` / production baseline `2.5.6.1 RC`
(`aaeae82b03f7459d23830505e24dd7257c3af161`) без изменения production.
Найдено и исправлено 10 новых проблем (1 High, 5 Medium, 4 Low): fatal DoS
protected/redacted direct control; смешанные Telegram update envelopes;
remote LLM DNS/SSRF/unbounded stream/UDS traversal; Voice breaker `HALF_OPEN`
stuck; broadcast cross-admin ownership; неполная/нетранзакционная очистка задач;
ambient proxy/redirect/unbounded sync Telegram; fail-open voice policy v2 scope;
пропуск dependency options в Security Gate; edge-case robustness. Всего в
реестре `TJ-SEC-2026-001..025`: 18 FIXED, 2 FALSE_POSITIVE (`003`, `010`), 5
`NOT_VERIFIED` (внешние/инфраструктурные/Live QA). Добавлены 1622 Phase II
сценария (всего 1683), Security Gate 2.0 (`qa/security_gate_2562.py`,
fast/release/deep + workflow `security-gate-2562.yml`), Bandit triage 141/141
(140 текущих + 1 историческое устранённое B310)
(0 High, без `nosec`), SBOM CycloneDX 1.5 (`SBOM_2562.cdx.json`), установщик
`ops/install_2562.sh` с backup до stop и auto-rollback, Linux lifecycle
2.5.6.2, flaky30 и performance workflows. Production не изменялся;
`installed.json` и `DEPLOYMENT_VERIFIED` не затрагивались. Windows portable
regression 3083/3083 PASS (`PORTABLE_FUNCTIONAL`); финальные Linux CI статусы
фиксируются в `evidence.json` на точном SHA. Live QA, Groq ZDR/Free,
root-права и systemd hardening остаются `NOT_VERIFIED`. Полные отчёты:
[SECURITY_PHASE2_EXECUTIVE_SUMMARY.md](SECURITY_PHASE2_EXECUTIVE_SUMMARY.md),
[SECURITY_PHASE2_AUDIT_REPORT.md](SECURITY_PHASE2_AUDIT_REPORT.md),
[SECURITY_PHASE2_FINDINGS.json](SECURITY_PHASE2_FINDINGS.json),
[SECURITY_PHASE2_REMEDIATION_REPORT.md](SECURITY_PHASE2_REMEDIATION_REPORT.md),
[SECURITY_PHASE2_QA_REPORT.md](SECURITY_PHASE2_QA_REPORT.md),
[SECURITY_PHASE2_COVERAGE_MATRIX.md](SECURITY_PHASE2_COVERAGE_MATRIX.md),
[SECURITY_PHASE2_BANDIT_TRIAGE.md](SECURITY_PHASE2_BANDIT_TRIAGE.md),
[SECURITY_PHASE2_INFRASTRUCTURE_REPORT.md](SECURITY_PHASE2_INFRASTRUCTURE_REPORT.md),
[SECURITY_PHASE2_SYSTEMD_REPORT.md](SECURITY_PHASE2_SYSTEMD_REPORT.md),
[SECURITY_PHASE2_PERFORMANCE_REPORT.md](SECURITY_PHASE2_PERFORMANCE_REPORT.md),
[SECURITY_PHASE2_FLAKY_TEST_REPORT.md](SECURITY_PHASE2_FLAKY_TEST_REPORT.md),
[SECURITY_PHASE2_PRIVACY_REPORT.md](SECURITY_PHASE2_PRIVACY_REPORT.md),
[SECURITY_PHASE2_COST_ZERO_REPORT.md](SECURITY_PHASE2_COST_ZERO_REPORT.md),
[SECURITY_PHASE2_RESIDUAL_RISKS.md](SECURITY_PHASE2_RESIDUAL_RISKS.md),
[SECURITY_PHASE2_DEPLOYMENT_PLAN.md](SECURITY_PHASE2_DEPLOYMENT_PLAN.md),
[SECURITY_PHASE2_ROLLBACK_PLAN.md](SECURITY_PHASE2_ROLLBACK_PLAN.md),
[SECURITY_PHASE2_OWNER_ACTIONS.md](SECURITY_PHASE2_OWNER_ACTIONS.md),
[SECURITY_PHASE2_USER_ANNOUNCEMENT.md](SECURITY_PHASE2_USER_ANNOUNCEMENT.md),
[SECURITY_PHASE2_LIVE_QA.md](SECURITY_PHASE2_LIVE_QA.md).
Ниже — сохранённое дополнение 2.5.6.1 и исторические разделы.

# Дополнение 2.5.6.1: security-hardening (2026-12-17)

Проведён ночной security-аудит ветки `opencode/security-hardening` от
`2.5.6.1 RC` (`aaeae82b03f7459d23830505e24dd7257c3af161`) без изменения
production. Подтверждено и исправлено 8 проблем (2 High, 4 Medium, 2 Low):
owner-команды архива больше не принимаются из чужого Business-текста;
malformed Telegram update/callback безопасно отбрасываются до очереди;
устранены quadratic ReDoS-пути в разборе whitespace; усилена валидация
callbacks, remote LLM URL, CI Actions и аварийного notifier; добавлена
очистка истёкших task tombstones/feedback. Дополнительно 2 находки
признаны false positive после проверки: TJ-SEC-2026-003 (граница watermark:
новое сообщение в ту же секунду — документированный контракт, old source
блокируется tombstone; попытка `<=` откатана после Linux memory gate) и
TJ-SEC-2026-010 (срабатывания Bandit). Добавлены 61 security-регрессия, бесплатный
`qa/security_gate_2561.py` и workflow `security-gate-2561.yml`, SBOM
CycloneDX (`SBOM_2561.cdx.json`) и опциональный
`ops/telegram-journal-hardened.conf` (не применён на production).
Полные отчёты: [SECURITY_AUDIT_REPORT.md](SECURITY_AUDIT_REPORT.md),
[THREAT_MODEL.md](THREAT_MODEL.md),
[SECURITY_FINDINGS.json](SECURITY_FINDINGS.json),
[SECURITY_REMEDIATION_REPORT.md](SECURITY_REMEDIATION_REPORT.md),
[SECURITY_QA_REPORT.md](SECURITY_QA_REPORT.md),
[SECURITY_INFRASTRUCTURE_REPORT.md](SECURITY_INFRASTRUCTURE_REPORT.md),
[SECURITY_PRIVACY_REPORT.md](SECURITY_PRIVACY_REPORT.md),
[SECURITY_COST_ZERO_PLAN.md](SECURITY_COST_ZERO_PLAN.md),
[SECURITY_INCIDENT_RESPONSE.md](SECURITY_INCIDENT_RESPONSE.md),
[SECURITY_COVERAGE_MATRIX.md](SECURITY_COVERAGE_MATRIX.md),
[SECURITY_EXECUTIVE_SUMMARY.md](SECURITY_EXECUTIVE_SUMMARY.md).
Linux CI на точном SHA ветки: security gate, native regression (1494/1494),
memory gates и lifecycle rehearsal — PASS. Реальный Telegram/Groq Live QA,
применение hardening на production и root-проверка прав остаются
`NOT_VERIFIED`; production `2.5.6.1 RC` остаётся
`INSTALLED_PENDING_LIVE_QA`, `DEPLOYMENT_VERIFIED` не создавался. Ниже —
сохранённые исторические разделы.

# 2.4.6 UI security delta

UI tokens/state are encrypted per profile, scoped, retention-bounded and revisioned. Every task/source is authorized again on interaction and actual dispatch. Multi-dialog queued snapshots are purged when any linked source is revoked or task data changes. Source HTML and links are escaped/whitelisted; callback data is byte-bounded. No source bodies are copied into UI session state. Installer/runtime remain root-owned, tests/migration unprivileged, original key files unchanged. Rollback strips new UI outbox metadata before old code resumes. These are implementation/test results, not an independent external audit. [QA](QA_2_4_6.md).

> Дополнение 2.4.5 RC: [Memory Precision](MEMORY_PRECISION_2_4_5.md), [Voice architecture](VOICE_ARCHITECTURE_2_4_5.md), [release report](RELEASE_2_4_5.md). Ниже — сохранённая базовая архитектура 2.4.4. Локальный текстовый NLP не использует облако; обычная речь передаётся Groq только после отдельных разрешений и Free/ZDR pre-flight.

# Безопасность 2.4.3

Приложение работает как journal, root исполняет только системный Python -I и защищённые source/runtime с проверенными родителями, файлами и symlink destinations. Старый доступный journal runtime от root не запускается. Кандидат/тесты не получают живые секреты; unittest запускается от journal. Права runtime читаемы при umask 077, запись остаётся root. Публичные замены используют directory descriptors, O_NOFOLLOW и fsync; undo проверяется до применения. [Аудит установщика](AUDIT_2_4_3.md).

Границы: официальный Telegram update → проверенный владелец → отдельный профиль/ключ → политика хранения → scoped job → правильный private recipient. Registry HMAC cid нельзя переназначить другому владельцу. Owner-only команды не принимают чужой chat_id или group sender. Новые connection snapshots сохраняют rights и user_chat_id; право mark-as-read не подменяет право получать Business Updates.

Контент/вложения/новый dialog registry зашифрованы Fernet, идентичности HMAC. WAL/secure_delete и сроки сохранены. Глобальный реестр user_id и часть operational metadata доступны оператору; это не схема шифрования против root. Ключи остаются в HOME службы, токен в приватном окружении/файле. Базы/ключи/логи не публикуются. Возврат старого DB snapshot может потерять события/вернуть прежние разрешения — штатный rollback меняет только код и runtime drop-ins.

Отключение соединения отменяет scoped выдачи, результаты загрузки отбрасываются; свежий GET не перекрывает более новое событие отключения. HTTP Bot API не выдаёт recipients, поэтому исключение отдельного чата без отдельного факта нельзя гарантированно обнаружить. Ранее принятый HTTP-запрос может завершиться после отзыва. /archive_delete удаляет собственный архив и прекращает хранение, explicit blocked автоматически не снимается. Прежние закрытые backups и уже отправленные копии не удаляются этим действием.

Probe и EventInspector сохраняют прежнюю изоляцию тестового чата, ограничение данных и сессии. Protected/ephemeral содержимое минимизируется в durable transport и не скачивается обычным архивом. Внешняя AI-обработка/новая Mini App не добавлены. Будущий web-интерфейс потребует отдельной проверки Telegram initData и авторизации каждого ресурса.

Full root/systemd/age, живые recipients и длительная нагрузка остаются QA. Общей жёсткой дисковой квоты/квоты регистраций пока нет. Приватного канала для security report нет: реальные секреты и переписку не размещать в публичных Issues.

## Дополнение 2.4.4

Task payload зашифрован существующим профильным Fernet, source/identity/owner lookup HMAC. Активность/expiry — операционные метаданные. Callback проверяет private owner, bot origin, ID и revision; ACK не содержит внутреннего routing marker при отправке в Telegram. Help/menu не расширяют права команд. Загрузка модели — только bounded checksummed JSON без выполнения объектов. CPU-код работает в ограниченных worker pools; сообщения не публикуются в логи/dataset. Новые триггеры privacy действуют даже при code rollback; зашифрованная scheduled-проекция совместима с 2.4.3. Отдельный QA/security проход выполнен тем же разработчиком, не является независимым внешним аудитом. Полного privileged install/decrypt-restore на VPS не выполнялось.
