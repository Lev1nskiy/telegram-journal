# Search Root Cause Report — 2.5.7.1 RC

## Воспроизведение на точном SHA 2.5.7 (`a805021fcb98281419248769ed8a89caee4761cc`)
Использован тот же synthetic corpus 2.5.7 (`qa/search_257/search_corpus.json`, 340 запросов: 300 answerable + 40 no-answer) и реальный encrypted fixture + `e5-small-int8`.

- 2.5.7: Recall@5 1.000000, но Correct Empty Rate **0.450000** (18/40), False Result Rate **0.550000** (22/40), Returned Result Precision низкая из-за выдачи нескольких «дополнительных» результатов по смыслу.
- Воспроизводимый сценарий no-answer: «Когда мы записались в парикмахерскую на стрижку?» → cosine ближайших сообщений ≥0.825 → semantic provider помещает их в очередь → `search_relevance_v3.select` при отсутствии reranker пропускает все `semantic >= threshold` → пользователь получает нерелевантные сообщения о встречах/договорах.
- Причина не в одном «плохом» запросе: распределение cosine E5 сжато (релевантные и нерелевантные бытовые фразы часто лежат в 0.80–0.90), поэтому глобальный порог 0.825 не является вероятностью релевантности; RRF объединяет ранги, но не доказывает соответствие; Top-K фактически заполнялся всем, что прошло порог.

## Полный путь запроса до исправления
`User Query → parse_query (фильтры/exact) → access/owner/scope filters → Lexical provider (rank_query: exact/morph/fuzzy) → Semantic provider (E5 cosine ≥0.825, heap 200, topic hints) → RRF fusion → select (lexical protected + semantic threshold) → UI snapshot/results`.

Нерелевантный кандидат получал право на выдачу на этапе **Relevance Validation**: её фактически не было для semantic-only кандидатов; порог проверял только сходство, а `select` не проверял даты, числа/коды, отрицания, покрытие сущностей запроса и не имел права вернуть пустую выдачу, кроме как при отсутствии кандидатов выше порога.

## Исправление
- Введён `search_relevance_gate.py`: query-aware anchors/entities, покрытие content/anchor термов с учётом морфологии/fuzzy, обязательные коды/числа, canonical date refs (включая отличие «во вторник» от «в следующий вторник»), полярность отрицаний, калиброванная logistic-оценка (`THRESHOLD=0.55`).
- Hard veto для сильных идентификаторов, дат и отрицаний применяется и к lexical, и к semantic кандидатам.
- Semantic-only пул ограничен top-24 по cosine; false semantic кандидаты отбрасываются; при отсутствии прошедших gate результатов возвращается пустая выдача с понятным сообщением UI.
- Dоcказательство устранения: на holdout 1.0000 Correct Empty и 0.0000 False Result; старый 40 no-answer regression проверен `qa/search_benchmark_257.py` (см. CI artifact/evidence).
