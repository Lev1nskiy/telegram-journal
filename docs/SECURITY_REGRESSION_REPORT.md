# Security Regression Report — 2.5.7.1 RC

## Сохранение предыдущих проверок
- 1683 security-сценария предыдущих релизов (Phase I/II + 2.5.7) сохранены; тесты не удалялись и не переименовывались; `qa.security_phase2_cases.all_cases()` содержит 1339 сценариев в 13+ категориях, `qa.test_security_phase2_2562`, `qa.test_security_regression_2561`, `qa.test_security_257`, `qa.test_security_gate_257` входят в regression/security CI.
- 16 новых security-тестов 2.5.7 сохранены (`qa/test_security_257.py`): pure modules, NLP bounds, feedback privacy, search filters, voice fixtures.
- Карта соответствия: старые файлы и сценарии не перемещались; новый слой 2.5.7.1 добавлен отдельными файлами `qa/security_2571_cases.py` / `qa/test_security_2571.py` / `qa/security_gate_2571.py` / `qa/test_security_gate_2571.py`.

## Новые сценарии 2.5.7.1 (197)
- `search_gate_decisions` (30): relevant/veto/low-confidence/fail-closed, code/date/polarity конфликты, nonfinite semantic, prompt injection не обходит anchor.
- `search_access_parser` (30): owner/chat/scope/media/period/version/transcript/attachment fail-closed, parser валидация и лимиты.
- `search_registry_bounds` (29): registry/model tamper, checksum/budget/URL/revision/license, bounded chunks/terms.
- `search_conflict_signals` (20): даты/недели/месяцы, отрицания/вежливые исключения, коды/числа.
- `search_privacy_static` (20): AST purity (нет сети/logging/файлов/eval), нет plaintext cache, status без query/embedding, prompt injection как данные.
- `search_resource_bounds` (28): huge/unicode/control/non-string/NaN входы, bounded terms/tokens/features.
- `search_revocation_fixture` (20): реальный synthetic encrypted fixture — отзыв доступа, удаление версии, очистка векторов/jobs, corrupt payload, model unavailable fallback, изоляция владельцев.
- `search_index_model_edges` (20): границы констант, access invariants в provider, frozen corpus hashes, отсутствие nosec.
Итого: **197** новых сценариев (минимум 150 выполнен); все PASS локально; внедрены в CI security fast.

## Остаточные риски
- Реальные production root/systemd hardening и VPS firewall/AppArmor проверки — NOT_VERIFIED (read-only диагностика без sudo пароля: UFW/AppArmor детали недоступны).
- Синтетические security fixtures не заменяют независимый аудит; новых High/Critical не найдено, Bandit High=0, pip-audit CI.
