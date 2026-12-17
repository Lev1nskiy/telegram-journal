# Deep Search 2.5.7.1 RC

Дополнение 2.5.7.1: `search_relevance_gate.py` + интеграция в `search_relevance_v3.py`; `search_models.json` включает `relevance_gate=true`, `gate_candidate_floor=0.72`; bounded semantic-only pool 24. Новый holdout 1000 запросов (SHA `9bb48706…`): Correct Empty Rate 1.0, False Result Rate 0.0, Hit@5/Recall@5 1.0, Returned Precision 1.0, MRR/nDCG@5 1.0. См. [SEARCH_ROOT_CAUSE_REPORT.md](SEARCH_ROOT_CAUSE_REPORT.md), [SEARCH_ARCHITECTURE_REPORT.md](SEARCH_ARCHITECTURE_REPORT.md), [SEARCH_QUALITY_REPORT.md](SEARCH_QUALITY_REPORT.md), [SEARCH_AB_TEST_REPORT.md](SEARCH_AB_TEST_REPORT.md), [SEARCH_ABLATION_REPORT.md](SEARCH_ABLATION_REPORT.md). Ниже — история 2.5.7.

# Deep Search 2.0 / 2.5.7 RC

Дополнение 2.5.7: `search_intent.py` извлекает содержательные термины разговорного запроса и добавляет ограниченное частичное морфологическое/fuzzy-совпадение (Damerau-Levenshtein), не ослабляя access-фильтры и exact-режим. Локальная MIT-модель `intfloat/multilingual-e5-small` закреплена в `search_models.json` и `SBOM_257.cdx.json`. 340 контрольных запросов: Recall@5 1.0, Precision@5 0.2, MRR 0.9708, nDCG@5 0.9784, p95 351.6 мс; отчёт [SEARCH_BENCHMARK_REPORT.md](SEARCH_BENCHMARK_REPORT.md), детали/ограничение пустой выдачи — [DEEP_SEARCH_REPORT.md](DEEP_SEARCH_REPORT.md).

# Deep Search V3 (история)
# Deep Search V3

Поиск объединяет точное, нечёткое и семантическое совпадение. Фильтры времени и собеседника проверяются локально. Явные фильтры имеют приоритет. Фраза об обещании отправить документы ищет обсуждение, а явно запрошенные документы отбираются по типу.

Выдача привязана к версии источника и повторно проверяет права при переходе. Подтверждённые ответы и релевантные соседние реплики остаются в одном диалоге и в пределах окна. Открытие источника выполняется только при доступности исходной записи. Rerankers и генеративные ответы остаются исследовательскими до допуска.
