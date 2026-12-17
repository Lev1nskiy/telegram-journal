# Telegram Journal 2.5.7.1 RC — Technical Report

## Область релиза
Точечный hotfix поисковой релевантности и надёжности поверх `2.5.7 RC` (`a805021fcb98281419248769ed8a89caee4761cc`) от production baseline `2.5.6.2 RC` (`0774083d7dea492fcc6c256dae2855ca7dc066a4`). Функциональный объём не расширялся: память, архив, голос, Story Insights и privacy/security архитектура сохранены; изменены поисковый gate, тестовые корпуса/QA, релизные скрипты/документация.

## Реализованные компоненты
- `search_relevance_gate.py` — pure in-memory query profile, candidate features, hard vetoes (strong ID/number/code conflict, date conflict, negation polarity) и калиброванная логистическая оценка (`THRESHOLD=0.55`), обученная только на dev и откалиброванная на calibration.
- `search_relevance_v3.py` — при включённом флаге `relevance_gate` (в `search_models.json`) semantic-only кандидаты ограничены пулом 24, сортируются по cosine, проходят hard-veto и adaptive gate; lexical/morph/fuzzy кандидаты также проходят hard-veto, но остаются самостоятельным доказательством. При выключенном флаге сохранено прежнее поведение для lifecycle/security-тестов.
- `search_providers.py` — при включённом gate semantic provider набирает кандидатов от `gate_candidate_floor=0.72`, сохраняя bounded heaps; добавлен пользовательский reason «Смысловое совпадение»; все access/owner/scope проверки и exact-режим не ослаблены.
- `search_models.json` — закреплённая модель `intfloat/multilingual-e5-small` (revision `614241f6…`, MIT, SHA-256 файлов не изменены), добавлены только флаги gate/floor.
- Корпус `qa/search_2571/`: dev 600, calibration 600, holdout 1000 запросов; всего 2200 уникальных; факты распределены по split-ам без пересечений; holdout SHA-256 `9bb4870608ac2ec69aa167be8a8c530314819862473b215c0d660230b94c9499` (в `manifest.json`).
- `qa/search_benchmark_2571.py` — реальный encrypted archive + реальный E5 ONNX, A/B/C (2.5.6.2, 2.5.7, 2.5.7.1) и ablations (lexical-only, semantic-only, hybrid без gate, hybrid+gate), все обязательные метрики и latency.
- `qa/security_2571_cases.py` / `qa/test_security_2571.py` — **197** data-driven сценариев в 8 категориях; `qa/security_gate_2571.py` — fast/release/deep; `qa/flaky_2571.py` — 50 повторов критических flow.
- `ops/install_2571.sh`, `ops/migrate_2571.py`, `ops/observe_2571.sh`, `qa/linux_release_2571.py`, `qa/run_hosted_release_2571.sh`, workflows `rc2571.yml`/`security-gate-2571.yml`, `tools/build_kit_2571.py`, `tools/verify_kit_2571.py`.

## Доказательства
- Search holdout: Hit@5 1.0000, Recall@5 1.0000, Returned Precision 1.0000, Correct Empty 1.0000, False Result 0.0000, False Empty 0.0000, MRR 1.0000, nDCG@5 1.0000; indexed 177 docs, failed_jobs 0.
- Memory: holdout rows 1200, Precision 1.0000, Recall 0.9777, FPR 0.0000, mandatory 32/32.
- Voice reference: Precision 1.0000, Recall 1.0000, parity 200/200, 200 OGG, audio_errors=[].
- Archive QA: 63/63 PASS.
- Windows portable regression: результат локального прогона прилагается отдельно (см. FULL_QA_REPORT.md); Linux CI results and artifacts привязаны в `evidence.json` финального SHA.
- 197 новых security-сценариев + 1683 прежних + 16 тестов 2.5.7; Bandit current warnings без High; SBOM `SBOM_2571.cdx.json`.

## Ограничения
Реальный Groq ASR/WER/CER/acoustic, production Live QA, фактическое 24-часовое наблюдение, production systemd/root hardening и синхронизация Google Drive Workspace — `NOT_VERIFIED`. Синтетические замеры не являются гарантией production-нагрузки или реального понимания любых частных переписок.
