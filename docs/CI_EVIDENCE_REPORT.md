# CI Evidence Report — 2.5.7.1 RC

## Принцип привязки
Все обязательные проверки выполняются на одном точном финальном SHA ветки `opencode/2.5.7.1`; результаты другого SHA не переносятся. Workflow: `.github/workflows/rc2571.yml` (regression, memory, search A/B/C+ablation, voice_archive, lifecycle for 2.5.6.2→2.5.7.1 and 2.5.7→2.5.7.1, performance 5..1000, soak 120 c, flaky50) и `.github/workflows/security-gate-2571.yml` (fast, release, deep).

Финальные GitHub Actions runs/artifacts для точного SHA фиксируются в `dist/2.5.7.1/evidence.json` (поля `ci.runs` с run/job/artifact IDs) и дублируются в итоговом ответе владельцу. Локальные проверки на момент подготовки отчёта: security 197 PASS, memory/search/voice/archive/holdout PASS, flaky_2571 50/50 PASS; Linux CI обязателен до READY_TO_DEPLOY.

## Локальные предусловия
- `qa/security_gate_2571.py --level fast` PASS; `qa/test_security_2571.py` 197/197 PASS; `qa/test_search_2571.py` PASS.
- `qa/search_benchmark_2571.py` holdout PASS; `qa/memory_quality_257.py` holdout PASS; `qa/voice_quality_257.py` PASS; `qa/archive_reliability_257.py` 63/63 PASS.
- Артефакты CI скачиваются и проверяются по SHA/JSON; `evidence.json` комплекта содержит `commit`, `ci.commit`, run/artifact IDs, SHA файлов и `checks=PASS`. `deferred` (Live QA/24h/real ASR/systemd hardening/workspace) остаётся `NOT_VERIFIED`.
