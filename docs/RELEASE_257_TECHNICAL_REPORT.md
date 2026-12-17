# Telegram Journal 2.5.7 RC — технический отчёт

## 1. Идентификация

- Релиз: **2.5.7 RC — Intelligence & Reliability Update**.
- Ветка: `opencode/2.5.7`; baseline: `2.5.6.2 RC` (`0774083d7dea492fcc6c256dae2855ca7dc066a4`).
- Статус до установки: `owner_approval=PENDING`, `deployment=NOT_DEPLOYED`, production не изменялся, `DEPLOYMENT_VERIFIED` не создавался.
- Все отчёты и SBOM входят в `docs/` и в `reports/` комплекта `dist/2.5.7/`.

## 2. Состав изменений

1. **Intelligent Memory 2.0:** новый композиционный intent-veto `memory_intent_v2.py` (оптатив, пожелания, формулы вежливости, идиомы, эмоциональные/бранные реакции, вопросы, сарказм, гипотезы, цитаты, пересказ, чужие поручения, неуверенность, past-report) с защитой подтверждений и реальных императивов; ограниченный rescue-путь `memory_typo.py` только для `IGNORE`; исправлены контекст (отмена, уточнение срока), исполнители, мультизадачи и разговорные сроки (`russian_time.py`, `journal_nlp.py`, `memory_context_v3.py`, `memory_eligibility.py`, `memory_v5.py`, `memory_pragmatics.py`, `reminders_engine.py`).
2. **Обратная связь «Это не задача»:** `memory_tasks.py` сохраняет в зашифрованном `jm_feedback` только `owner/chat/cid/body_key` (SHA-256-подобный 32-hex сигнатуру нормализованных токенов без plaintext), блокирует повторную автоматическую задачу в том же scope, не влияя на другие чаты/профили/формулировки; legacy-задачи «Дай бог» выявляются `cleanup_candidates` только как диагностика без автоудаления.
3. **Archive Reliability + PR №27:** перенесены совместимые изменения `dialog_archive.py`, `journal_access.py`, `journal_accounts.py`: consent boundary `since_cid/since_message_id`, `connection_status`, `status_state`, `ja_dialog_skips`, `ja_limit_state`, атомарный cursor/transaction, ограниченные лимиты и пропуски; добавлены 355 строк регрессий PR в `qa/test_dialog_archive.py`/`qa/test_native_access.py`. Phase I/II security-исправления не откатывались.
4. **Deep Search 2.0:** `search_intent.py` удаляет разговорные question/helper-слова, добавляет частичное морфологическое/fuzzy-совпадение (Damerau-Levenshtein с ограничениями) и сохраняет access-фильтры и exact-режим; `search_providers.py` использует `rank_query` в lexical и exact-путях. Тяжёлая инфраструктура и платные embeddings не добавлялись; локальная MIT-модель `intfloat/multilingual-e5-small` (revision фиксирован, SHA-256 в `search_models.json`/SBOM).
5. **Voice:** архитектура 2.5.6.1/2.5.6.2 сохранена; голосовые расшифровки проходят тот же Memory pipeline; 200 синтетических OGG-фикстур и эталонных расшифровок проверены локально. Реальный Groq ASR, WER/CER и acoustic Live QA не выполнялись и честно обозначены `NOT_VERIFIED`.
6. **Безопасность/производительность/релиз:** `qa/security_gate_257.py` (fast/release/deep), `qa/test_security_257.py`, `qa/test_security_gate_257.py`, `ops/install_257.sh`, `ops/migrate_257.py`, `ops/baseline_2_5_6_2.sha256`, `qa/linux_release_257.py`, `qa/run_hosted_release_257.sh`, `qa/benchmark_performance_257.py`, `qa/soak_257.py`, `qa/archive_reliability_257.py`, workflows `rc257.yml`/`security-gate-257.yml`, kit builder/verifier 257, SBOM и 30 отчётов; версии `VERSION`, `bot_22_experimental.VERSION`, `release_notes.json`, receipt/rollback обновлены до 2.5.7 RC.

## 3. Ключевые измеренные результаты

| Метрика | Baseline 2.5.6.2 | 2.5.7 RC | Изменение |
|---|---:|---:|---:|
| Memory Precision (holdout 1200) | 0.954111 | 1.000000 | +0.045889 |
| Memory Recall (holdout 1200) | 0.925788 | 0.977737 | +0.051949 |
| Memory FPR (holdout 1200) | 0.036309 | 0.000000 | -0.036309 |
| Mandatory 32/32 | — | 32/32 | 100% PASS |
| Search Recall@5 (340 запросов) | 0.980000 | 1.000000 | +0.020000 |
| Search MRR | 0.947532 | 0.970833 | +0.023301 |
| Search nDCG@5 | 0.954986 | 0.978419 | +0.023433 |
| Voice reference pipeline Precision / Recall | 0.937107 / 0.993333 | 1.000000 / 1.000000 | 0.062893 / 0.006667 |
| Windows portable regression | 3083/3083 (2.5.6.2) | 3123/3123 локально (7b384ff); финальный SHA и Linux CI — в evidence.json | PASS |
| RAM / CPU / p95 overhead | 1.00 | ≤ +1.48% / +6.25% / +3.20% (локально 5..25; полный 5..1000 — CI exact SHA) | ≤10% PASS |
| Security Gate 2.0 fast/release/deep | PASS (2.5.6.2) | fast: PASS локально/CI; release/deep: CI exact SHA artifacts (evidence.json) | сохранено и расширено |

## 4. Проверки и ограничения

- Полный список тестов и артефактов: [FULL_QA_REPORT.md](FULL_QA_REPORT.md), [SECURITY_REGRESSION_REPORT.md](SECURITY_REGRESSION_REPORT.md), [PERFORMANCE_REPORT.md](PERFORMANCE_REPORT.md), [VOICE_QA_REPORT.md](VOICE_QA_REPORT.md), [ARCHIVE_RELIABILITY_REPORT.md](ARCHIVE_RELIABILITY_REPORT.md).
- CI на точном финальном SHA: workflows `Journal 2.5.7 RC` (regression/memory/lifecycle/performance/flaky30) и `Journal security gate 2.5.7` (fast/release/deep). Результаты и artifact IDs фиксируются в `dist/2.5.7/evidence.json` и `review.json`; отчёт не выдаёт локальный Windows-прогон за Linux CI.
- `NOT_VERIFIED`: реальный Groq ASR Live QA/WER/CER, production Live QA, 24-часовое наблюдение, root-права production, systemd hardening drop-in, синхронизация Workspace. Production не изменялся; установка — только владельцем после отдельного разрешения.
