# Исследование локальных embedding-моделей — 02.12.2026

Выбран `intfloat/multilingual-e5-small`, официальный INT8 ONNX, revision `614241f622f53c4eeff9890bdc4f31cfecc418b3`, MIT. Это лучший измеренный компромисс в данном исследовании, а не утверждение о лучшей модели вообще. Пакеты CPU-only: ONNX Runtime/tokenizers/numpy и закреплённые транзитивные зависимости в `requirements-search.lock`. PyTorch, transformers, удалённый код модели и внешние embedding API не входят в production runtime.

## Данные и независимость

Публичный `kaengreg/rus-scifact`: 5183 научных текста; 200 dev, 300 test и 100 control запросов, 40 дополнительных no-answer запросов (20 calibration/20 holdout). Corpus, queries и qrels загружаются по pinned revisions/SHA256 из скрипта `qa/research_search_250.py`; происхождение и суммы находятся в raw JSON. Классификация релевантности взята из внешних qrels. Корпус не размножен из шаблонов и не содержит личной переписки. Порог и RRF weight выбирались только по dev+calibration. Научный домен ограничивает перенос на бытовую переписку. Малый независимый разговорный smoke из 40 вручную написанных разных ситуаций и 20 отрицательных запросов проходит настоящий search adapter отдельно, без перенастройки модели/порога.

Полный research: [Actions 46841750858](https://github.com/Lev1nskiy/telegram-journal/actions/runs/46841750858), SHA `d6e322e0008cbb623c37677e4a946f7a77861985`. Это сравнение encoder/rank на публичном корпусе; оно не подменяет позднейшие замеры encrypted index/UI/runtime. Все четыре варианта выполнены, raw JSON: [small INT8](qa-250/model-e5-small-int8.json), [small FP32](qa-250/model-e5-small-fp32.json), [base INT8](qa-250/model-e5-base-int8.json), [MiniLM INT8](qa-250/model-minilm-int8.json).

## Фактическое сравнение, 300 test queries

| Вариант, hybrid | Recall@5 | Recall@10 | MRR@10 | nDCG@10 | No-answer FPR, 20 | RSS loaded / peak, MiB |
|---|---:|---:|---:|---:|---:|---:|
| E5 small INT8 | 0.6182 | 0.6993 | 0.5440 | 0.5753 | 0.20 | 553 / 773 |
| E5 small FP32 | 0.6415 | 0.7046 | 0.5575 | 0.5870 | 0.10 | 887 / 1157 |
| E5 base INT8 | 0.3805 | 0.4363 | 0.3532 | 0.3658 | 0.05 | 707 / 932 |
| MiniLM multilingual INT8 | 0.4394 | 0.5236 | 0.3781 | 0.4071 | 0.05 | 547 / 788 |

Research RSS включает весь процесс с корпусом/запросами/матрицей сходств; это не idle-memory runtime. Раннеры имеют разные CPU/облака; абсолютную разницу времени нельзя считать строгим speed ratio моделей. E5 base оказался хуже на этом наборе с собственным dev-порогом; это не универсальный вывод о base.

Выбранная модель, сравнение режимов:

| Режим | Recall@5 | Recall@10 | MRR@10 | nDCG@10 | No-answer FPR |
|---|---:|---:|---:|---:|---:|
| Прежний lexical rank | 0.0447 | 0.0447 | 0.0500 | 0.0459 | 0 |
| Semantic | 0.6179 | 0.6982 | 0.5374 | 0.5696 | 0.20 |
| Hybrid RRF | 0.6182 | 0.6993 | 0.5440 | 0.5753 | 0.20 |

Control hybrid Recall@5 0.6700, MRR@10 0.6360, nDCG@10 0.6442. Цель Recall@5 ≥0.85 **не достигнута** на независимом научном наборе. Отрицательная выборка мала; 4 ложных ответа из 20 не доказывают общий FPR 20% в личной переписке, но показывают реальный риск. Порог 0.825 не является гарантией релевантности. Перенастройка по финальному holdout ради красивого показателя не выполнялась.

Отдельный [разговорный smoke](qa-250/conversation-quality.json), `95d4a5d`/Actions46880482954: 40 diverse вручную написанных источников, 40 paraphrase/identifier запросов и20 negative через полный product adapter. Baseline Recall@5/Recall@10/MRR/nDCG =0.05/0.05/0.05/0.05; semantic иhybrid =0.85/0.875/0.7744/0.7997. Negative FPR: baseline0, semantic/hybrid6/20=0.30. Набор мал и написан разработчиком до первого прогона на нём; 85% на этом smoke не заменяют независимый scientific holdout. Ложные ответы остаются известным ограничением, порог по этим результатам не перенастраивался.

## Выбор и исключённые альтернативы

E5 small INT8 теряет около 2.3 процентного пункта Recall@5 относительно FP32 при существенно меньших весах и RSS. MiniLM близок по памяти, но ниже по measured retrieval. [Карточка E5 small](https://huggingface.co/intfloat/multilingual-e5-small) требует query/passages prefixes; они соблюдены. Размер weights 118346824 bytes, tokenizer 17082730 bytes, dimension 384, mean pooling, L2 normalization, max 256 tokens. Файл INT8 имеет название AVX512/VNNI; реальная CPU-совместимость проверена на runner, а доступность на конкретном VPS требуется preflight-загрузкой от имени journal. Гарантия для произвольных старых CPU не заявляется.

[RuBERT tiny2](https://huggingface.co/cointegrated/rubert-tiny2) — MIT, русский encoder 29.4M, dimension 312, рекомендован CLS pooling. Официальные assets исследованы, но собственный ONNX export/quantization не выполнен; непроверенный derivative без ясной карточки/лицензии не принят. Качество/память этого кандидата здесь **NOT_MEASURED**, он не включён в таблицу фактических прогонов. [ru-en-RoSBERTa](https://huggingface.co/ai-forever/ru-en-RoSBERTa) — MIT, русско-английский retrieval с особыми prefixes и CLS; карточка рассмотрена, локального прогона нет. [BGE-M3](https://huggingface.co/BAAI/bge-m3) — MIT, dimension 1024, длинный multilingual encoder; исключён из runtime-кандидатов по классу размера и сложности относительно ограниченного VPS, measured RSS/quality здесь не заявлены. Следующее расширение исследования можно проводить без изменения выбранной runtime-поставки.

## Память и поставка

Отдельный чистый процесс memory probe ([Actions](https://github.com/Lev1nskiy/telegram-journal/actions/runs/46843975729)) после загрузки занимает около 507 MB; отключение prepacking/оптимизации не решает цель дополнительного idle ≤350 MiB. Цель idle остаётся **не достигнутой**. Product benchmark отдельно измеряет total RSS до/после модели и пик; краткий текстовый архив даёт иной пик, чем матрица research. Peak budget и 10k latency оцениваются по [реальному индексу](SEARCH_BENCHMARK.md).

Точные revision, SHA256, размер, tokenizer version и compatibility hash находятся в `search_models.json`. Они проверяются manifest tool, root helper и encoder. Root helper скачивает только два pinned HTTPS-asset, ограничивает размер, fsync+atomic replace и сверяет checksum; private archive/query к поставщику не отправляются. `NOTICE.json` сохраняет происхождение и ссылку на лицензию. Без weights runtime сообщает MODEL_UNAVAILABLE и оставляет lexical fallback; автоматического скачивания нет.
