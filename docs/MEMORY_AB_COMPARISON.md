# Memory A/B Comparison — 2.5.6.2 RC vs 2.5.7 RC

Одинаковые синтетические данные, одинаковый base timestamp `1812522600`, зона `Europe/Moscow`, изолированные дочерние интерпретаторы для baseline (`2.5.6.2`, `0774083d7dea492fcc6c256dae2855ca7dc066a4`) и candidate.

| Метрика | Split | Baseline 2.5.6.2 | 2.5.7 RC | Абсолютная разница | Статус candidate |
|---|---|---:|---:|---:|---|
| Precision | dev 400 | 0.914439 | 1.000000 | +0.085561 | PASS |
| Recall | dev 400 | 0.939560 | 1.000000 | +0.060440 | PASS |
| FPR | dev 400 | 0.073394 | 0.000000 | -0.073394 | PASS |
| Precision | **holdout 1200** | 0.954111 | **1.000000** | +0.045889 | PASS |
| Recall | **holdout 1200** | 0.925788 | **0.977737** | +0.051949 | PASS |
| F1 | **holdout 1200** | 0.939736 | **0.988743** | +0.049007 | PASS |
| FPR | **holdout 1200** | 0.036309 | **0.000000** | -0.036309 | PASS |
| Mandatory | 32 | — | 32/32 | — | PASS |

- Ошибки baseline на holdout: 24 FP / 40 FN; candidate: 0 FP / 12 FN. Снижение FP на 24 при росте TP на 28 — измеримое улучшение без «обнуления» Recall.
- Dev и holdout SHA-256: dev `596d0e582ed5a93bf8e540c4909c50e15bf68183bb6a8f1ab9048fc941f5bdc2`, holdout `5b4c521b0451ce83d3521b9c10ecab03450475be35eeba05d9fbdfc4d0cce335`; mandatory SHA-256 `23054edeca69ad138a34686035ff44e2e36cd47f803ba5fb5ccc4c9cf28000c3`.
- Сравнение поиска, голоса, архива, производительности и ресурсов — в отдельных отчётах ([SEARCH_BENCHMARK_REPORT.md](SEARCH_BENCHMARK_REPORT.md), [VOICE_QA_REPORT.md](VOICE_QA_REPORT.md), [ARCHIVE_RELIABILITY_REPORT.md](ARCHIVE_RELIABILITY_REPORT.md), [PERFORMANCE_REPORT.md](PERFORMANCE_REPORT.md)).
