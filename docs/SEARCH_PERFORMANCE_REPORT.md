# Search Performance Report — 2.5.7.1 RC

## Замер на holdout (одинаковый harness)
| Вариант | p50 ms | p95 ms | p99 ms | mean ms | process wall s |
|---|---|---|---|---|---|
| 2.5.6.2 | 209.96 | 229.27 | 252.21 | 212.63 | 219.30 |
| 2.5.7 | 216.15 | 228.34 | 258.69 | 217.72 | 224.20 |
| 2.5.7.1 | 210.77 | 229.85 | 245.84 | 212.90 | 218.84 |

- 2.5.7.1 относительно 2.5.7 на этом прогоне: p95 +0.66%, p99 -4.97% (цель ≤+10%; отдельный Linux CI performance job измеряет 5..1000 профилей).
- Кандидатный пул semantic-only ограничен 24 кандидатами; query profile/features и bounded Russian stemmer считаются в памяти, без сетевых/дисковых операций; pymorphy forms и отдельные основы слов кэшируются bounded LRU. Reranker не загружается, модель и индекс не меняются.
- Проверка RAM/CPU/p95/p99 для синтетических популяций 5..1000 — `qa/benchmark_performance_2571.py` (artifact в CI evidence). Ноутбучные/Windows измерения не выдаются за VPS.
- Cold start/модель: model_load и index_seconds в JSON benchmark; на holdout: model load 1.44 c, index 2.78 c, search loop p95 229.85 ms.
