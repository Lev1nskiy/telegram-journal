# Security Regression Report 2.5.7 RC

## Сохранение предыдущего уровня

- Phase I/II security suites не отключены и не ослаблены: `qa.test_security_phase2_2562` (1339 сценариев) и `qa.test_security_regression_2561` + сопутствующие Phase I/II тесты; всего сохранено **1683** security-сценариев (по отчётам 2.5.6.2).
- Новые проверки 2.5.7: **16** тестов в `qa/test_security_257.py` (12) и `qa/test_security_gate_257.py` (4); в полном прогоне учитываются вместе с существующими.
- Security Gate 2.5.7 `qa/security_gate_257.py`: расширяет `security_gate_2562`/`2561`; fast — PASS локально (и подтверждается CI artifact `security-gate-257-fast`); release/deep — CI artifacts `security-gate-257-release`/`deep` на точном финальном SHA, результаты привязаны в `evidence.json` комплекта; без отключения прежних проверок и без `nosec`-подавлений.
- Workflows `security-gate-257.yml`: fast (gate + Phase I/II/257 regression), release (gate + manifest verify + pip-audit), deep (Bandit rescan + deep gate); pinned actions, `contents: read`, `persist-credentials: false`.

## Новые проверки (перечень)

1. `test_new_pure_modules_are_network_file_and_log_free` — AST-запрет сети/логов/файлов/БД в `memory_intent_v2.py`, `memory_typo.py`, `search_intent.py`.
2. `test_optative_and_emotional_messages_cannot_become_tasks` — hard negative безопасность памяти.
3. `test_long_unicode_and_repeated_inputs_are_bounded` — устойчивость к длинным/повторяющимся входам и некорректным типам.
4. `test_typo_repair_has_bounds_and_does_not_rewrite_ordinary_speech` — ограниченность rescue-пути, отсутствие обхода hard exclusion.
5. `test_search_intent_is_bounded_and_exact_mode_stays_exact` — лимит 16 терминов, exact не fuzzy.
6. `test_search_matches_access_filters_are_fail_closed` — chat/time/direction/media/links/edited/versions/transcript/attachment фильтры.
7. `test_feedback_signature_is_stable_hash_only_and_normalized` — только хеш, bounded.
8. `test_feedback_scope_is_owner_chat_and_connection_isolated` — изоляция owner/chat/cid.
9. `test_feedback_row_is_encrypted_metadata_without_plaintext` — отсутствие plaintext в `jm_feedback`.
10. `test_feedback_block_survives_profile_reopen_and_redelivery` — перезапуск/повторная доставка.
11. `test_voice_fixture_manifest_hashed_and_malformed_ogg_rejected` — целостность 200 OGG, отказ malformed OGG, отсутствие ключей.
12. `test_sbom_and_release_checks_are_wired_for_257` — наличие/консистентность SBOM/проверок 2.5.7.
13–16. `qa/test_security_gate_257.py`: fast gate на релизном дереве, SBOM/30 отчётов, отказ kit verifier на unsafe path/битом manifest, контракт release gate.

## Результат

- Локальный запуск новых security/gate тестов: см. [FULL_QA_REPORT.md](FULL_QA_REPORT.md) (Windows portable) и CI artifact `security-gate-257-fast` (Linux exact SHA). Docker/root/systemd hardening не входит в автоматический security gate и остаётся `NOT_VERIFIED`.
