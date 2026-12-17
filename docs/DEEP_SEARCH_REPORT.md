# Deep Search 2.0 Report 2.5.7 RC

## Архитектура и изменения

- Гибридный поиск сохранён: SQLite FTS/lexical (`search_providers.LexicalSearchProvider`), морфология/точные/fuzzy правила `search_matching.py`, локальная семантическая модель `intfloat/multilingual-e5-small` (`e5-small-int8`, MIT, revision `614241f622f53c4eeff9890bdc4f31cfecc418b3`), topic/контекстная переранжировка `search_relevance_v3.py`, RRF без смешения шкал.
- Добавлен `search_intent.py`: извлечение содержательных терминов запроса (удаление вопросительных слов и разговорных helper-глаголов, ограничение 16 терминами), частичное морфологическое/fuzzy-сопоставление с ограниченным Damerau-Levenshtein (короткие термины не fuzzy), exact-режим остаётся строгим. `LexicalSearchProvider` и exact-ветка `SemanticSearchProvider` используют `rank_query`.
- Доступ и приватность: перед любым поиском проверяются `allowed(query.owner, query.filters.chat)`/`allowed_scope`/`matches`; фильтры chat/time/direction/media/links/edited/versions/transcript/attachment остаются fail-closed; поисковый индекс/embeddings не содержат plaintext за пределами защищённого архива и не обходят consent boundary; тяжёлая инфраструктура/платные API не добавлялись.
- Индексация/UI: существующие очередь/переиндексация/кнопки «Источник»/«Контекст» сохранены; пустая выдача обрабатывается без заполнения нерелевантными результатами «для количества».

## Результаты

- Контрольный корпус: 340 запросов (300 answerable: exact/morphological/typo/paraphrase/context по 60; 40 no-answer), 300 синтетических сообщений; SHA-256 корпуса `42c3a04b9fdb2ed6f05e26af99768fb67a7dbee2ee4ed5a602301dccc01622bb`.
- Абсолютные метрики и A/B — в [SEARCH_BENCHMARK_REPORT.md](SEARCH_BENCHMARK_REPORT.md): Recall@5 100.0000%, Precision@5 0.2000, MRR 0.9708, nDCG@5 0.9784, p95 351.6 мс.
- Ограничение: на no-answer запросах E5-порог даёт 45% корректно пустых (22 из 40 false non-empty); absolute cosine E5 мал и пересекается с парафразами (примеры prompt-пар 0.82–0.866), поэтому жёсткий content-gate ухудшил бы поиск по смыслу. Это зафиксировано в [RESIDUAL_RISKS.md](RESIDUAL_RISKS.md); пустая выдача по-прежнему поддерживается и не подменяется случайными результатами.
