# Аудит корпуса 2.5.1.1

Frozen 2.5.1 (280 строк) не изменён: SHA256 `e4c2de1566f336c8ef2640f7a65149a417969f57f0a503e2082d44a0098f19cb`. Его baseline precision=1.0, recall=0.857, F1=0.923 сохранились.

V4 conversation corpus содержит авторские synthetic care/idiom/request/ordinary contrast pairs и role variants. Train/validation/test разделены по исходной фразе, не случайным строкам. Использован только train старого V3. Runtime export — ограниченный checksummed JSON, scorer parity <1e-8. После анализа pipeline failures этот test повторно использовался при отладке правил: он не независимый end-to-end holdout.

Новый frozen audit V2: 170 естественных role-specific сценариев, SHA `be23bb497dad53fd5e2f3afbf4fde649e85d73f0af680f6f2c32d1cc50a87561`; не использовался для обучения/подбора порога. Результат: precision 0.852, recall 1.0, FPR 0.0645 — NO_GO по общему NLP quality. На основании этого audit правила не исправлялись.

Gold создан и семантически просмотрен ассистентом. Независимый human audit и отдельная reference LLM: NOT VERIFIED. `audit_semantic_2511.py` только помечает подозрительную грамматику/refs, не переписывает labels.
