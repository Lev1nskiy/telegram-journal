# Search Ablation Report — 2.5.7.1 RC

## Компоненты
- `lexical_only`: только exact/morph/fuzzy lexical provider (`--exact`/lexical path), без semantic и gate;
- `semantic_only`: только E5 cosine provider с исходным порогом 0.825, без lexical и gate;
- `hybrid_no_gate`: lexical + semantic RRF + исходный select без adaptive gate;
- `2.5.7.1`: hybrid + adaptive relevance gate (hard-veto + calibrated classifier).

| Вариант | Hit@5 | Recall@5 | Returned P | Correct Empty | False Result | MRR | nDCG@5 |
|---|---|---|---|---|---|---|---|
| lexical_only | 0.5897 | 0.5897 | 0.9978 | 0.9969 | 0.0031 | 0.5897 | 0.5897 |
| semantic_only | 1.0000 | 1.0000 | 0.0322 | 0.0813 | 0.9187 | 1.0000 | 1.0000 |
| hybrid_no_gate | 1.0000 | 1.0000 | 0.0322 | 0.0813 | 0.9187 | 1.0000 | 1.0000 |
| 2.5.7.1 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 0.0000 | 1.0000 | 1.0000 |

## Интерпретация
- Lexical-only обеспечивает высокую точность/пустоту, но теряет paraphrase/семантические запросы (Recall@5 ниже).
- Semantic-only находит смысловые совпадения, но при пороге 0.825 даёт высокий False Result на no-answer.
- Hybrid без gate наследует ложные semantic-only результаты (RRF не является проверкой релевантности).
- Hybrid + adaptive gate даёт одновременно высокий Recall@5 и Correct Empty Rate; вклад компонентов измерим, сложность ограничена bounded pool 24 и pure Python-функциями.
