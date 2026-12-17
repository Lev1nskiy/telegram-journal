# Phase II — QA-отчёт (2.5.6.2 RC)

Дата: 2026-12-17. Ветка: `opencode/security-hardening-phase2`.
База Phase II: `d06218ba018ec793213e1df9821548c60222b0e4` (Phase I);
production baseline: `2.5.6.1 RC`
(`aaeae82b03f7459d23830505e24dd7257c3af161`).
Production не изменялся. Все проверки синтетические, без реальных
Telegram-аккаунтов, Groq-ключей и пользовательских данных.

## 1. Наборы тестов и фактические результаты

| Набор | Количество | PASS | FAIL | ERROR | SKIP | Статус |
|---|---:|---:|---:|---:|---:|---|
| `qa/security_phase2_cases.py` + `qa/test_security_phase2_2562.py` (Phase II) | 1622 | 1622 | 0 | 0 | 0 | PASS (локально; Linux CI на точном SHA — artifact) |
| `qa/test_security_regression_2561.py` (Phase I) | 61 | 61 | 0 | 0 | 0 | PASS |
| Всего security-сценариев | 1683 | 1683 | 0 | 0 | 0 | PASS (цель ≥1400 перекрыта) |
| Полный `qa/local_qa_2511.py` (Windows) | 3083 | 3083 | 0 | 0 | 0 | PASS (`PORTABLE_FUNCTIONAL`; 6 платформенных кейсов исключены, 289 c) |
| Целевые deployment/voice/secrets тесты | 239 | 239 | 0 | 0 | 0 | PASS (локально) |
| Broadcast automation/admin + RR34 + Phase II regressions | 53 | 53 | 0 | 0 | 0 | PASS (локально) |
| Phase II Supply Chain группа | 89 | 89 | 0 | 0 | 0 | PASS |
| `qa/security_gate_2562.py --level fast` | 6 проверок | 6 | 0 | 0 | 0 | PASS |
| `python -m py_compile` изменённых модулей | 12+ | PASS | 0 | 0 | 0 | PASS |
| `bash -n ops/install_2562.sh`, `qa/run_hosted_release_2562.sh` | 2 | PASS | 0 | 0 | 0 | PASS |
| `pip-audit -r requirements.lock -r requirements-nlp.lock` | lock-файлы | — | 0 vulns | — | — | PASS («No known vulnerabilities found») |
| Bandit 1.9.4 (root+ops+tools, без qa) | 140 текущих + 1 историческое | High 0 / Medium 19 / Low 121 | — | — | — | 141 запись triage (49 FP, 91 acceptable, 1 defense-in-depth), 0 подтверждённых |
| Secrets scan (`security_gate_2562` / Phase I regex) | все файлы | 0 секретов | — | — | — | PASS |
| Linux native regression (CI) | — | — | — | — | — | См. `evidence.json` → `checks.regression` (artifact `rc2562`) |
| Linux memory gates (CI) | — | — | — | — | — | См. `evidence.json` → `checks.memory` (artifact `rc2562`) |
| Linux lifecycle 2.5.6.1 → 2.5.6.2 (CI) | — | — | — | — | — | См. `evidence.json` → `checks.lifecycle`/`rollback`/`migration` |
| Security Gate 2.0 release/deep (CI) | — | — | — | — | — | См. `evidence.json` → `checks.security_gate` |
| flaky30 (CI, 30 повторов) | 30 итераций | — | — | — | — | См. `evidence.json` → `checks.flaky30` |
| performance 5..1000 (CI) | 8 популяций | — | — | — | — | См. `evidence.json` → `checks.performance` |
| Реальный Telegram/Groq Live QA | — | — | — | — | — | `NOT_VERIFIED` (только владелец после установки) |

**Важно:** Windows-прогон (3083/3083 PASS) даёт только
`PORTABLE_FUNCTIONAL` и не заменяет Linux. Финальные Linux-статусы
фиксируются в `evidence.json` релизного комплекта на точном SHA; сборка
комплекта блокируется, если любой обязательный gate не `PASS`.

## 2. Промежуточный CI-прогон (SHA `244ab17f4329`)

На промежуточном коммите `244ab17f4329` (до исправлений harness и
добавления полного набора отчётов) workflows дали:

- `Journal security gate 2.5.6.2` (run 50006614218): job `fast` — **PASS**
  (включая Phase II + Phase I security suites); job `release` — FAIL только
  из-за отсутствовавших на тот момент 13 отчётов `docs/SECURITY_PHASE2_*`
  (сейчас созданы); `deep` — skipped (зависит от release).
- `Journal 2.5.6.2 RC` (run 50006614428): job `verify (regression)` —
  **PASS** (Linux native regression, exact SHA); `verify (memory)` —
  **PASS** (memory gates); job `lifecycle` — FAIL: synthetic systemd fixture
  подменял `urllib.request.urlopen`, а новый sync Telegram использовал
  hardened opener напрямую и не видел подмену (`ApiError 503`, runtime не
  дошёл до readiness). Исправлено: `bot_22_experimental._safe_urlopen`
  определяет тестовую подмену stdlib `urlopen` и использует её, в production
  всегда работает hardened opener; поведение покрыто существующими
  monkeypatch-тестами (`test_dialog_archive`, `test_servercheap_stabilization`).
- `Journal Phase II stability and performance 2.5.6.2` (run 50006614478):
  `performance` для users 5–100 — **PASS** (max overhead 2.53%, median 0.57%),
  users 250–1000 — FAIL baseline и candidate одинаково из-за жёсткого 20 c
  лимита в тестовом harness `qa/benchmark_concurrency.py` (не дефект
  продукта). Лимиты масштабированы по числу пользователей; финальный прогон
  5–1000 — на точном SHA. Job `flaky30` на промежуточном SHA завершался,
  результат не переносится на финальный SHA.

На следующем промежуточном SHA `6bcef7aa62d0` (после добавления отчётов,
Bandit triage 141 и установки зависимостей в deep job):

- `Journal security gate 2.5.6.2` (run 50011750016): `fast`, `release`,
  `deep` — все **PASS** (0 findings; deep Bandit rescan: 140 текущих
  предупреждений, High 0; coverage/inventory PASS).
- `Journal 2.5.6.2 RC` (run 50011750333): native Linux regression —
  **3117/3117 PASS**, 0 fail/errors/skip (`NATIVE_REGRESSION`,
  `working_tree_dirty=false`); memory gates — **PASS**; lifecycle rehearsal —
  **PASS** (40/40 проверок, включая install, backup/restore, migration ×2,
  health, crash recovery, rollback, reinstall).
- `Journal Phase II stability and performance 2.5.6.2` (run 50011750057):
  `performance` — candidate прошёл 250/500/1000 пользователей, но baseline
  `aaeae82` падал из-за собственных старых 20-секундных констант harness
  (`Mixed load timeout`/`Controlled benchmark timeout`); исправлено
  масштабированием только констант таймаута в изолированном baseline-checkout
  (`patch_legacy_harness`), продуктовый код baseline не менялся. `flaky30` —
  все 30 итераций тестов прошли (`Ran 17 tests ... OK`), но обёртка падала на
  печати JSON из-за отсутствующего `import json`; импорт добавлен.
  Финальные результаты этих двух jobs — только в `evidence.json`/артефактах
  на точном финальном SHA; без PASS релизный комплект не собирается.

Ни один из промежуточных результатов не объявляется финальным PASS:
точный SHA, run/job/artifact IDs и статусы фиксируются в `evidence.json`
после повторного запуска CI на финальном коммите.

## 3. Воспроизводимые команды

```bash
python -m unittest qa.test_security_phase2_2562 qa.test_security_regression_2561
python qa/local_qa_2511.py --output OUT/regression.json
python qa/security_gate_2562.py --level fast --output OUT/security-gate-fast.json
python qa/security_gate_2562.py --level deep \
  --bandit-report OUT/bandit.json --output OUT/security-gate-deep.json
python qa/benchmark_security_phase2.py --baseline BASELINE_WORKTREE \
  --output OUT/performance-2562.json --include-1000 --timeout 600
python qa/repeat_flaky_phase2.py --iterations 30 --output OUT/flaky30.json
python -m pip_audit -r requirements.lock -r requirements-nlp.lock
python tools/release_manifest.py verify --archive --root .
bash -n ops/install_2562.sh qa/run_hosted_release_2562.sh
python tools/verify_kit_2562.py --kit dist/2.5.6.2
```

Bash-синтаксис проверялся Git Bash (`bash -n`), Linux lifecycle/Security
Gate/regression — в GitHub Actions Ubuntu 24.04 Python 3.12.

## 4. Покрытие и статистика

- Phase II: 14 категорий, 1622 сценария (все непустые, без дублей имён,
  проверяется `qa/security_gate_2562.py --level deep`):
  authorization_isolation 216, telegram_ingress 178, sqlite_integrity 138,
  task_memory 156, files_media 78, voice_asr 130, llm_network 134,
  story_vault 146, secrets_privacy 92, supply_chain 89, concurrency_fault 105,
  resource_limits 63, backup_migration 73, phase2_regressions 24.
- Phase I: 61 сценарий; итого 1683.
- Bandit: 140 текущих предупреждений (High 0, Medium 19, Low 121) — 49
  `FALSE_POSITIVE`, 91 `ACCEPTABLE_WITH_DOCUMENTED_REASON`, плюс 1
  историческое устранённое B310 (`DEFENSE_IN_DEPTH_IMPROVEMENT`), 0
  `CONFIRMED_VULNERABILITY` (всего 141 запись triage); `nosec` отсутствует.
  Phase I имел 134 (20 Medium), один B310 удалён заменой raw `urlopen` в
  `bot.telegram` на hardened opener; добавление `tools/build_security_kit_2562.py`
  дало 7 Low (B404/B603/B607), B608 в `bot_22_experimental.py` сдвинулся 239→256.
- SBOM: `docs/SBOM_2562.cdx.json`, CycloneDX 1.5, 47 компонентов, root
  version `2.5.6.2 RC`.
- Новые находки Phase II: 10 исправлено (1 High, 5 Medium, 4 Low); всего в
  реестре 25 записей: 18 FIXED, 2 FALSE_POSITIVE, 5 NOT_VERIFIED.

## 5. Ограничения и честные статусы

- Реальный Telegram/Groq Live QA, Story Live, production root-проверки и
  применение systemd hardening — `NOT_VERIFIED`; см.
  [SECURITY_PHASE2_RESIDUAL_RISKS.md](SECURITY_PHASE2_RESIDUAL_RISKS.md) и
  [SECURITY_PHASE2_LIVE_QA.md](SECURITY_PHASE2_LIVE_QA.md).
- Production не изменялся; `installed.json` не перезаписывался;
  `DEPLOYMENT_VERIFIED` не создавался; массовые объявления не отправлялись.
- `qa/linux_release_2562.py` — изолированная Linux-репетиция
  install/backup/restore/migrate×2/health/crash recovery/rollback/reinstall,
  а не production-установка; установщик `ops/install_2562.sh` проверяется
  статически/синтаксически и в репетиции, на production не запускался.
