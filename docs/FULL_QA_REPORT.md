# Full QA Report — 2.5.7.1 RC

## Синтетические / локальные проверки
- Windows portable regression: **3346/3346 PASS**, 0 fail/errors/skip, scope `PORTABLE_FUNCTIONAL`; точный SHA и источник результата привязаны в `evidence.json` → `ci.local_windows`.
- Memory holdout 1200: 1.0000/0.9777/FPR 0.0000, mandatory 32/32; dev+holdout pipeline PASS.
- Search holdout 1000: quality gate PASS; Hit@5 1.0000, Recall@5 1.0000, Returned Precision 1.0000, Correct Empty 1.0000, False Result 0.0000, MRR 1.0000, nDCG@5 1.0000.
- Search corpus 2200 unique (dev 600/calibration 600/holdout 1000; 550 no-answer); ablation/A-B/C в `search-quality-2571.json`.
- Voice reference 200 OGG: Precision 1.0000, Recall 1.0000, parity 200/200; real ASR — NOT_VERIFIED.
- Archive QA 63/63 PASS; security 197 новых + 1683 прежних + 16 тестов 2.5.7; Security Gate fast/release/deep PASS (CI artifacts).
- Flaky: `qa/flaky_2571.py` 50/50 PASS (search/gate critical flows), old concurrency flaky 50/50 в CI; performance 5..1000 и soak 120 c в CI; lifecycle оба пути в CI.
- Release kit: `tools/verify_kit_2571.py --kit dist/2.5.7.1` PASS; SHA256SUMS проверены; staging на VPS — см. STAGING_REPORT.md/evidence.

## Linux CI
Точный финальный SHA, run/job/artifact IDs и результаты `NATIVE_REGRESSION` (≥3158 тестов, 0 fail/errors/skip) фиксируются в `evidence.json`/CI_EVIDENCE_REPORT.md. Локальный Windows-прогон не заменяет Linux-доказательство. Production не изменялся.
