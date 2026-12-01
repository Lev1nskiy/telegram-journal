# Автономные инструменты NLP и сборки релиза

Здесь находятся генераторы синтетических наборов, обучение классификаторов, калибровка и оценка качества/производительности. Для обучения нужны зависимости `requirements-nlp.lock`; приложению достаточно `requirements.lock`.

Базовый порядок: `build_nlp_dataset.py`, `evaluate_nlp.py`, `calibrate_nlp.py`, `evaluate_runtime_nlp.py`, `build_context_dataset.py`, `evaluate_context.py`. Отдельные группы сценариев проверяют `evaluate_challenge.py` и `evaluate_temporal.py`. Скрипты не читают рабочие профили и не обращаются к Telegram. Подробности: [набор NLP](../docs/NLP_DATASET.md), [производительность](../docs/PERFORMANCE_REPORT.md).

`release_manifest.py` формирует `SHA256SUMS` по raw Git blobs выбранного коммита или дерева индекса, а также проверяет чистый checkout, `git archive`, внутренние суммы моделей и подлинный baseline 2.4.6. Рабочие файлы не используются как источник сумм и не нормализуются во время проверки. [Порядок сборки и проверок](../docs/RELEASE_MANIFEST_2_4_7.md).
