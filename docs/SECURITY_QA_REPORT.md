# QA-отчёт security-аудита (2.5.6.1 security-hardening)

Дата: 2026-12-17. Ветка: `opencode/security-hardening`.
База: `aaeae82b03f7459d23830505e24dd7257c3af161` (`2.5.6.1 RC`).
Production не изменялся. Все тесты синтетические, без сети, реальных
Telegram-аккаунтов, Groq-ключей и пользовательских данных.

## 1. Наборы тестов и фактические результаты

| Набор | Фактическое количество | PASS | FAIL | ERROR | SKIP | Статус |
|---|---:|---:|---:|---:|---:|---|
| `qa/test_security_regression_2561.py` (новый) | 61 | 61 | 0 | 0 | 0 | PASS (Windows portable) |
| Полный `qa/local_qa_2511.py` (с новым модулем) | 1460 | 1460 | 0 | 0 | 0 | PASS (Windows portable) |
| Из них существующий regression baseline | 1399 | 1399 | 0 | 0 | 0 | PASS (Windows portable; baseline до добавления security suite) |
| Voice 2.5.6.1 gates (включая 629 новых) | 629 | 629 | 0 | 0 | 0 | PASS (локально; входит в полный regression) |
| `qa.test_auth_policy_2551` | включён в 1399 | PASS | 0 | 0 | 0 | PASS (локально) |
| `qa.test_story_bridge`, `test_legal_2552`, broadcast suites | включены в 1399 | PASS | 0 | 0 | 0 | PASS (локально) |
| `qa/security_gate_2561.py` | 5 проверок | 5 | 0 | 0 | 0 | PASS |
| `pip-audit -r requirements.lock` | 31 завис. | — | 0 vulns | — | — | PASS (локально) |
| `bandit -r . -x qa,docs,dist,nlp,.git` | 26 553 LOC | High 0 / Medium 20 / Low 114 | — | — | — | Medium проверены вручную (B608/B310/B103) |
| Ruff `--select S` | 103 замечания | — | — | — | — | проверены: S608/S310/S603/S607/assert/pass в допустимых контекстах |
| Secrets scan (regex + `security_gate_2561.py`) | все отслеживаемые файлы | 0 секретов | — | — | — | PASS |
| Linux native regression | — | — | — | — | — | `NOT_VERIFIED` до запуска CI на точном SHA |
| Linux lifecycle (install/backup/restore/rollback/reinstall) | — | — | — | — | — | `NOT_VERIFIED` до запуска CI на точном SHA |
| Реальный Groq ASR / Live QA | — | — | — | — | — | `NOT_VERIFIED` (только владелец, после установки/отдельного решения) |

**Важно:** Windows-прогон даёт только `PORTABLE_FUNCTIONAL`. Он не
подменяет Linux-права, systemd, age, Vault permissions, root ownership и
реальный Telegram/Groq Live QA. Эти пункты остаются `NOT_VERIFIED` до
соответствующих запусков.

## 2. Воспроизводимые команды

Из корня checkout в venv с `requirements.lock`, `requirements-nlp.lock`
(на Windows используется `windows_import_compat` из `qa/local_qa_2511.py`):

```bash
python qa/local_qa_2511.py --output OUT/regression.json
python -m unittest qa.test_security_regression_2561
python qa/security_gate_2561.py --output OUT/security-gate.json
python -m pip_audit -r requirements.lock -r requirements-nlp.lock
python tools/release_manifest.py verify --archive --root . --output OUT/manifest.json
```

Linux CI (после push ветки; workflow автоматически на push и вручную):

```bash
# .github/workflows/security-gate-2561.yml
#   exact commit + manifest verify -> security suite -> static gate -> pip-audit
# .github/workflows/rc2561.yml (workflow_dispatch на точном SHA ветки)
#   verify(regression/memory) + lifecycle
```

## 3. Точный SHA и привязка

- База аудита: `aaeae82b03f7459d23830505e24dd7257c3af161`.
- Изменения безопасности находятся в ветке `opencode/security-hardening`;
  финальный SHA ветки фиксируется в `git rev-parse HEAD` и в итоговом
  сообщении агента после коммита. `SHA256SUMS` генерируется
  `tools/release_manifest.py generate` из Git-дерева и проверяется
  `verify --archive --root .`; Windows-прогон выполнялся на commit с
  изменениями кода/тестов/документации, `SHA256SUMS`-коммит не меняет код.
- CI-артефакты Linux привязываются к `GITHUB_SHA`; отчёт обновляется по
  результатам запуска на точном SHA ветки.

## 4. Покрытие нового Security Regression Suite (61 тест)

| Направление | Тесты | Что доказано |
|---|---:|---|
| Авторизация/изоляция/Telegram ingress | 12 | malformed/cross-profile/owner-команды/revocation/callback sender |
| Callbacks и UI | 7 | malformed action/query, foreign owner/chat/revision, memory/deep-search/story/broadcast guards |
| Task Manager/watermark/tombstones | 4 | same-second replay blocked by tombstone, next-second allow, profile-local, expired cleanup |
| ReDoS/resource limits | 3 | линейная обработка длинного whitespace, filler/reassurance semantics |
| Файлы/медиа/SQLite/криптография | 8 | plaintext-at-rest, tamper fail-closed, key isolation, CSV/multipart/path/budget/Ed25519 |
| LLM/Prompt Injection | 6 | strict proposal schema, quote allowlist, remote URL SSRF guard, hard exclusion override prevention |
| Voice/Story/privacy | 7 | attestation fail-closed/limits/key preservation/no TTL, Vault AEAD, consent/revoke, notice escaping |
| Supply Chain/CI/systemd | 6 | pinned Actions, read-only permissions, no persisted credentials, no secrets, hardening profile, emergency notifier trust_env |
| Combined-сценарии | 4 | cross-profile callback replay, revoked archive stale results, prompt injection, spoofed private sender |

Полный существующий набор (1399 тестов) дополнительно покрывает Voice
(629 новых), Task Manager TMSC-00..25, Story/legal, Broadcast, Deep Search,
архив/медиа, память, recovery и concurrency.

## 5. Ограничения и честные статусы

- **Linux memory gate на промежуточном SHA:** попытка трактовать
  `stamp <= watermark` как security-исправление (TJ-SEC-2026-003) уронила
  `qa/clear_mass_256.py` (`boundary_and_archive`) в CI; изменение откатано,
  находка классифицирована `FALSE_POSITIVE`, `clear_mass_256.py` — 9/9 PASS,
  security-тест проверяет блокировку replay старого источника. Это отдельно
  подтверждает, что Windows portable не заменяет Linux memory gate.
- `NOT_VERIFIED`: Linux native regression и Linux lifecycle на финальном
  security-SHA (требуется запуск workflow/стенда; Windows не заменяет;
  workflow `security-gate-2561.yml` и `rc2561.yml` запускаются на точном SHA
  ветки, результаты привязываются к `GITHUB_SHA` и artifacts).
- `NOT_VERIFIED`: реальный Groq ASR, ZDR/Free Plan/billing console и
  Telegram Live QA — только владелец/после установки.
- `NOT_VERIFIED`: production-права `/etc/telegram-journal` и
  `/opt/telegram-journal/app` (нет sudo в read-only сессии).
- `NOT_VERIFIED`: применение systemd hardening profile на production
  (подготовлен, не установлен).
- `NOT_VERIFIED`: remote LLM реальный провайдер (по умолчанию отключён).
- `FALSE_POSITIVE`: 20 Medium Bandit (B608/B310/B103) проверены вручную и
  не являются подтверждёнными уязвимостями.
