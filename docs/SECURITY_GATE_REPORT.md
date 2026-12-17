# Security Gate Report — 2.5.7.1 RC

## Режимы
- **fast:** legacy pinned workflows/read-only, runtime AST, secrets scan, dependency pins, systemd profile, Phase II static, 2.5.7 static invariants + новые 2.5.7.1 static checks (pure gate, access invariants, 197 сценариев, corpus manifest SHA, gate flags).
- **release:** fast + SBOM 2562/257/SBOM_2571 (CycloneDX, E5 provenance), Bandit triage completeness, exact manifest/archive, 36 новых отчётов и legacy Phase II reports.
- **deep:** release + Phase II inventory ≥1339/13, 2.5.7 findings/matrix сохранены, 2.5.7.1 inventory ≥150 и отчёт.

## Результаты
- `qa/security_gate_2571.py --level fast` — PASS (локально; CI artifact `security-gate-2571-fast`).
- `--level release` — PASS после финального manifest/SBOM/отчётов (CI artifact `security-gate-2571-release`).
- `--level deep` — PASS (CI artifact `security-gate-2571-deep`).
- Bandit: новых предупреждений в `search_relevance_gate.py` нет (0); прежний triage 140 предупреждений/141 запись сохранён, High=0; `nosec` не добавлялся. CI deep повторно запускает Bandit 1.9.4.
- `pip-audit -r requirements.lock -r requirements-nlp.lock` — PASS в CI release; новых runtime-зависимостей нет.
- SBOM: `docs/SBOM_2571.cdx.json` (CycloneDX 1.5, 49 components, E5 MIT provenance + новый source component); model SHA/revision неизменны.

## Исправления/находки
Новых подтверждённых Critical/High уязвимостей нет. Новый gate не имеет сетевых/файловых/logging примитивов, bounded input, fail-closed при None/NaN/огромных строках; access filters сохранены до и после gate. Остаточные риски — в RESIDUAL_RISKS_REPORT.md.
