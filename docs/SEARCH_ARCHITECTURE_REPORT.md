# Search Architecture Report — 2.5.7.1 RC

## Поток
`Query → parse_query → owner/scope/retention/access filters → candidate retrieval (lexical exact/morph/fuzzy + E5 semantic cosine) → dedup/RRF → Adaptive Relevance Gate → ranking → snapshot UI`.
Доступ и фильтры проверяются до расшифрования/ранжирования; gate не является источником доступа и не может расширить scope.

## Уровень 1 — нормализация
NFKC + casefold + ё→е, bounded tokenization (≤768 токенов), content_terms ≤16, anchor terms (существительные/прилагательные/числа/LATIN/UNKN), weak framing terms исключаются; извлекаются canonical date refs (weekday + следующий, today/tomorrow/aftertomorrow, через неделю/месяц, месяцы), отрицания (вежливые «не подскажешь» не считаются отрицанием), коды/числа. Для сохранения recall на словоформах/опечатках добавлен bounded Russian suffix stemmer (`stem`, кэш ≤8192 отдельных слов) и сравнение основ для деривационных/опечаточных совпадений без ослабления edit/ratio порогов; слабые вопросительные/тематические слова не используются как anchor, но hard-veto и проверка доступа не ослаблены.

## Уровень 2 — кандидаты
- Lexical: `search_matching.rank` + `search_intent.rank_query` (exact/morph/fuzzy, bounded, без plaintext индекса).
- Semantic: локальный `e5-small-int8` (`query:`/`passage:` префиксы, mean pooling, L2, max 256 токенов), cosine по зашифрованным векторам; при включённом gate floor 0.72, heap ≤200, top-24 передаётся в gate. RRF weight 0.5 сохранён.
- Модель остаётся `intfloat/multilingual-e5-small`, revision `614241f622f53c4eeff9890bdc4f31cfecc418b3`, MIT; SHA-256 и размеры закреплены в `search_models.json`.

## Уровень 3 — оценка и gate
Features: `semantic`, `anchor_match_ratio`, `anchor_missing_ratio`, `content_match_ratio`, `jaccard`, `content_fuzzy_ratio`, `anchor_fuzzy_ratio`. Калибровка v2 (stem-aware): обучение на dev (600 запросов), порог 0.55 выбран на calibration (600 запросов; non-veto negatives max 0.4537, positives min 0.7402), holdout 1000 не использовался для настройки. Hard veto: `strong_id_conflict`, `date_conflict`, `negation_mismatch`.
Решения: `RELEVANT`/`RELEVANT_LEXICAL`, `LOW_CONFIDENCE`, `NOT_RELEVANT_*`; пустой результат — валидный `ADAPTIVE_EMPTY`.

## Уровень 4 — формирование ответа
Принятые gate результаты сортируются в исходном порядке ранжирования и ограничиваются `MAX_RESULTS`/`query.limit`; Top-5 — максимум, не обязательное заполнение. При пустой выдаче UI показывает: «По этому запросу релевантных сообщений не найдено. Попробуй уточнить формулировку или выбрать другой режим поиска.» Внутренние коэффициенты/embeddings в обычном UI не показываются; status содержит только bounded counts.

## Почему выбран этот подход
E5 cosine распределён сжато; один глобальный порог даёт 55% ложных непустых выдач на no-answer. Reranker-модели в проекте не валидированы (порог давал низкий recall/высокую стоимость). Гибридный query-aware gate с hard-veto и лёгкой калиброванной моделью сохраняет semantic recall при отсутствии ложной выдачи, не добавляет сетевых/платных зависимостей и укладывается в CPU/RAM бюджеты. Абляция на holdout: см. SEARCH_ABLATION_REPORT.md.
