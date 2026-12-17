# Search Benchmark Report — A/B 2.5.6.2 RC vs 2.5.7 RC

## Методика

- Корпус `qa/search_257/search_corpus.json`: 300 синтетических сообщений, 340 запросов (300 answerable + 40 no-answer), SHA-256 `42c3a04b9fdb2ed6f05e26af99768fb67a7dbee2ee4ed5a602301dccc01622bb`.
- Каждый прогон — отдельный дочерний процесс с реальным `HybridSearchProvider`, локальной моделью `e5-small-int8` (SHA-256 в `search_models.json`), изолированным зашифрованным SQLite-профилем; baseline root — чистый `2.5.6.2` (`0774083d7dea492fcc6c256dae2855ca7dc066a4`), candidate — `2.5.7`.
- Метрики: Recall@5 ≥95% (обязательный gate), hit@1, Precision@5, MRR, nDCG@5, Correct Empty Rate / no-answer FPR, латентность p50/p95/p99; индекс 300 документов, failed_jobs 0.

| Метрика | Baseline 2.5.6.2 | 2.5.7 RC | Δ | Порог/статус |
|---|---:|---:|---:|---|
| Recall@5 | 0.980000 | **1.000000** | +0.020000 | ≥0.95 PASS |
| Hit@1 | 0.923333 | **0.943333** | +0.020000 | — |
| Precision@5 | 0.196000 | 0.200000 | +0.004000 | — |
| MRR | 0.947532 | **0.970833** | +0.023301 | — |
| nDCG@5 | 0.954986 | **0.978419** | +0.023433 | — |
| Correct Empty Rate (40 no-answer) | 0.450000 | 0.450000 | +0.000000 | — |
| No-answer FPR | 0.550000 | 0.550000 | +0.000000 | — |
| Latency p50 / p95 / p99, мс | 332.6 / 348.0 / 367.8 | 314.6 / 351.6 / 448.9 | p95 +1.02% | p95 ≤+10% PASS |
| Indexed docs / failed jobs | 300 / 0 | 300 / 0 | — | PASS |

## По категориям (Recall@5 / Hit@1)

| Категория | Baseline | 2.5.7 RC |
|---|---:|---:|
| exact (60) | 0.9667 / 0.9167 | 1.0000 / 0.9167 |
| morphological (60) | 1.0000 / 0.9833 | 1.0000 / 0.9667 |
| typo (60) | 0.9333 / 0.8333 | 1.0000 / 0.9167 |
| paraphrase (60) | 1.0000 / 0.9833 | 1.0000 / 1.0000 |
| context (60) | 1.0000 / 0.9000 | 1.0000 / 0.9167 |

- Model load 1.5019 c, index 3.6726 c; quality_gate **PASS**, A/B result **PASS**.
- Baseline misses 6 (4 typo, 2 exact), candidate misses 0. Ограничение по пустой выдаче описано в [DEEP_SEARCH_REPORT.md](DEEP_SEARCH_REPORT.md) и [RESIDUAL_RISKS.md](RESIDUAL_RISKS.md).
