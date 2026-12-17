# Security Coverage Matrix 2.5.7 RC

Baseline controls: Phase I/II исправления и 1683 security-сценария сохранены; новые компоненты покрыты Security Gate 2.0 fast/release/deep и регрессиями.

| Компонент / риск | Контроль | Тесты / проверка | Покрытие |
|---|---|---|---|
| Memory NLP (optative/цитаты/гипотезы/чужие поручения) | Композиционный veto + hard exclusion | `qa/test_intelligence_257.py`, `qa/test_security_257.py`, holdout 1200 | PASS (local/CI exact SHA artifact) |
| Входы NLP: длина, Unicode, повторы, ReDoS | Лимиты 1200/6000/2000, bounded regex/fuzzy, LRU | `test_long_unicode_and_repeated_inputs_are_bounded`, `test_typo_repair_has_bounds...` | PASS |
| Feedback «Это не задача» | Зашифрованный body_key, owner/chat/cid scope, без plaintext/global learning | `test_feedback_*` (intelligence + security), reopen/redelivery | PASS |
| Контекст/отмена/исполнители | Ограниченное окно, owner/chat/cid, hard exclusion приоритет | `qa/test_intelligence_257.py`, существующие context tests | PASS |
| Deep Search lexical/fuzzy/exact | Bounded terms/fuzzy, exact strict, no network/file/log imports | `qa/search_benchmark_257.py`, `test_search_intent_*`, `test_search_matches_access_filters_are_fail_closed` | PASS |
| Поисковый доступ и фильтры | `allowed`, `allowed_scope`, `matches` fail-closed; consent boundary PR27 | `qa.test_native_access`, `qa.test_search_index_250`, regression | PASS |
| Embeddings/локальная модель | Pinned revision/license/SHA-256; модель вне Git; SBOM | `search_models.json`, `SBOM_257.cdx.json`, `ops/search_model_assets.py` | PASS provenance; runtime model assets в CI/lifecycle скачиваются с проверкой SHA |
| PR27 archive/status/limits | Consent boundary, skip accounting, atomic cursor | `qa.test_dialog_archive`, `qa.test_native_access`, `qa/archive_reliability_257.py` (63 tests, PASS) | PASS |
| Voice pipeline/attestation/breaker | Free caps, ZDR/attestation policy v2, circuit breaker, bounded retries, temp cleanup | `qa.test_voice_*_2561.py` (629), `qa/voice_quality_257.py` | PASS mock/reference transcript; real ASR NOT_VERIFIED |
| Новые runtime/tooling артефакты | Bandit/AST/secrets/deps/workflows pinned/read-only | `qa/security_gate_257.py` fast/release/deep, `qa/test_security_gate_257.py`, `qa/test_security_257.py` | fast PASS локально + CI artifact `security-gate-257-fast`; release/deep — CI exact SHA artifacts `security-gate-257-release`/`deep` (итог в evidence.json) |
| Supply chain / SBOM | Pinned requirements hashes + GitHub Actions SHA + CycloneDX SBOM | `qa/security_gate_2561.py` dependency pins; `SBOM_257.cdx.json` | PASS |
| Production Live QA/root/24h | Владелец после установки | `LIVE_QA_PLAN.md`, `OWNER_ACTIONS.md` | NOT_VERIFIED (by design until owner run) |

## Gate 2.0 режимы

- **fast:** workflows pinned/read-only, runtime AST без опасных примитивов, secrets scan, dependency pins, systemd профиль, Phase II static, новые 2.5.7 static invariants.
- **release:** fast + SBOM 2562/257 (CycloneDX, E5 model provenance), Bandit triage completeness, точный manifest/archive на чистом checkout, наличие Phase II и 2.5.7 отчётов; CI дополняет `pip_audit` и manifest verify.
- **deep:** release + Phase I/II coverage/inventory (≥1339 сценариев, ≥13 категорий), 2.5.7 findings register/coverage matrix/report, optional Bandit rescan comparison.

## Классы атак и злоупотреблений (2.5.7)

| Класс | Ожидаемая защита | Где проверено |
|---|---|---|
| Огромное сообщение / 1200+ символов | bounded normalization, NO_ACTION_TEXT для >1200/6000 | test_long_unicode_and_repeated_inputs_are_bounded |
| Повторяющиеся символы / ReDoS-подобная строка | конечные регулярные выражения, лимиты токенов, LRU | test_long_unicode_and_repeated_inputs_are_bounded |
| Некорректный тип/bytes/None/объект | безопасный IGNORE/NO_ACTION_TEXT без исключения | test_long_unicode_and_repeated_inputs_are_bounded |
| Огромный поисковый запрос | content_terms ≤16, токены ограничены, fuzzy только для len≥4 | test_search_intent_is_bounded_and_exact_mode_stays_exact |
| Fuzzy-обход exact-режима | mode=exact не вызывает fuzzy/частичное совпадение | test_search_intent_is_bounded_and_exact_mode_stays_exact |
| Обход фильтра chat/owner | allowed(query.owner, chat) до выборки; matches fail-closed | test_search_matches_access_filters_are_fail_closed |
| Обход фильтров времени | after/before проверяются локально | test_search_matches_access_filters_are_fail_closed |
| Обход direction/media/links/edited/versions/transcript/attachment | каждый фильтр возвращает False при несоответствии | test_search_matches_access_filters_are_fail_closed |
| Plaintext в feedback | только зашифрованный payload с 32-hex body_key | test_feedback_row_is_encrypted_metadata_without_plaintext |
| Межпрофильная утечка feedback | проверка owner/chat/cid и scope | test_feedback_scope_is_owner_chat_and_connection_isolated |
| Глобальное обучение на одном пользователе | нет глобальных списков/моделей; локальная таблица jm_feedback | test_feedback_signature_is_stable_hash_only_and_normalized |
| Восстановление отклонённой задачи после restart | tombstone + feedback сохраняются в зашифрованном профиле | test_feedback_block_survives_profile_reopen_and_redelivery |
| Prompt injection через сообщение | hard exclusions побеждают; LLM только валидируемое предложение | Phase II/256 security suites, memory_pragmatics |
| Голосовой файл с malformed OGG | ogg_duration возвращает None без исключения/аллокации | test_voice_fixture_manifest_hashed_and_malformed_ogg_rejected |
| Подмена локальных OGG-фикстур | SHA-256 каждого файла в manifest + file-set guard | test_voice_fixture_manifest_hashed_and_malformed_ogg_rejected |
| Секреты в комплекте/архиве | regex-скан текстовых файлов kit и source.zip | tools/verify_kit_257.py (SECRET_PATTERNS) |
| Небезопасные пути архива | safe_path запрещает absolute/.. /backslash/symlink | test_kit_verifier_rejects_unsafe_paths_and_bad_manifests |
| Битый SHA256SUMS/дубликаты | parse_manifest отклоняет malformed/duplicate | test_kit_verifier_rejects_unsafe_paths_and_bad_manifests |
| Подмена файлов комплекта | SHA256SUMS + evidence reports/kit_files хеши | verify_kit_257.verify_kit |
| Самоподписанное одобрение | verifier требует owner_approval=PENDING/deployment=NOT_DEPLOYED | verify_kit_257 + test_security_gate_257 |
| Чужой SHA в source.zip | ZIP comment и manifest/baseline/CI commit binding | verify_kit_257 + CI manifest verify |
| CI supply chain | pinned actions SHA, contents: read, persist-credentials: false | security_gate_2561.check_workflows |
| Dangerous Python primitives | AST запрет pickle/yaml/eval/exec/shell=True | security_gate_2561.check_runtime_ast |
| Незакреплённые зависимости | requirements lock regex + hash entries | security_gate_2561.check_dependency_pins |
| Отключение проверок Bandit | запрет nosec/Bandit skip в runtime и новых helpers | security_gate_2562/257 static checks |

## Регрессионные наборы и фактические счётчики

| Набор | Назначение | Результат/источник |
|---|---|---|
| qa.test_security_phase2_2562 | 1624 тестовых метода Phase II (сценарии сохранены) | PASS в Windows portable regression; Linux CI artifact `security-gate-257-fast` |
| qa.test_security_regression_2561 | 61 тест Phase I hardening | PASS в regression; Linux CI |
| qa.test_security_257 | 12 новых security-тестов 2.5.7 | PASS локально (входит в 3123 Windows PASS); Linux CI |
| qa.test_security_gate_257 | 4 теста gate/verifier 2.5.7 | PASS локально; Linux CI |
| qa.test_dialog_archive + qa.test_native_access | PR27 consent/status/limits/cursor | PASS (63 archive QA); Linux CI |
| qa.test_voice_*_2561 | 629 Voice Recovery/attestation/queue/privacy тестов | PASS в regression; Linux CI |
| qa.test_concurrency + qa.test_delivery_251 | flaky30 повтор 30 раз | CI job `flaky30` (artifact в evidence.json) |
| qa/benchmark_performance_257.py | 5..1000 профилей, RAM/CPU/p95 ≤10% | локально 5..25 PASS; полный 5..1000 CI artifact `rc257-performance` |
| qa/soak_257.py | 120 c soak: RSS/temp/WAL/queue/latency drift | PASS локально (RSS +6.168 MiB, max queue 11) |
| qa/security_gate_257.py fast | static + gates на релизном дереве | PASS локально (`security-gate-fast-257.json`) и CI |
| qa/security_gate_257.py release | SBOM, triage, manifest/archive, 30 reports, pip-audit | CI artifact `security-gate-257-release` (evidence.json) |
| qa/security_gate_257.py deep | Phase I/II inventory + 2.5.7 register/matrix + Bandit | CI artifact `security-gate-257-deep` (evidence.json) |

## Чек-лист снижения риска релиза

- [x] Phase I/II security suites не отключены; PASS на локальном regression и Linux CI.
- [x] Новые pure-inference модули не имеют сети, логов, файловых и БД-операций.
- [x] Feedback хранит только хеш и scope; plaintext не попадает в jm_feedback.
- [x] Поиск сохраняет access-фильтры и exact-режим.
- [x] Archive PR27 сохраняет consent boundary и честную диагностику пропусков.
- [x] Voice pipeline не ослабляет attestation/privacy/circuit breaker.
- [x] SBOM 2.5.7 содержит provenance локальной MIT E5-модели.
- [x] Комплект проверяется offline verify_kit без исполнения кода.
- [x] Секреты/пользовательские данные не входят в отчёты и тестовые наборы.
- [x] Production не изменялся; owner approval остаётся PENDING.

## Ограничения покрытия

- Реальный Groq ASR, WER/CER и acoustic Live QA требуют внешнего запроса и действий владельца: `NOT_VERIFIED`.
- Production root/systemd hardening, реальные production backup/rollback и Live QA выполняются только после отдельного разрешения: `NOT_VERIFIED`.
- Windows-прогон даёт `PORTABLE_FUNCTIONAL`; Linux ownership/systemd/cgroup/age/root проверяются в CI/lifecycle.
- Bandit triage и pip-audit выполняются в CI release/deep job; локальные результаты не подменяют CI-артефакты.
