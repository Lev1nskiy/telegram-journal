# Сравнение rerankers

Измерены закреплённые ONNX mMARCO MiniLM int8 и BGE v2-m3 int8; для Qwen3 Reranker 0.6B Q8 использован закреплённый llama.cpp. Лицензии и источники перечислены в `THIRD_PARTY_MODELS_2511.md`. Загрузка происходила вне production.

На 12 темах ×84 текстах единый порог mMARCO при precision 1.0 дал test recall 0.139. BGE при строгом выбранном пороге не нашёл test positives. Простое .9 для E5 дало test recall 0.056. Это подтверждает опасность подмены калибровки высоким порогом.

Qwen3 Reranker на ограниченном weather probe: precision 1.0, recall 0.667, 20 пар за 22.05 секунды на локальном CPU. Первоначальный запрос 84 пар превысил 60 секунд. Probe не независимый test: порог и оценка на одних 20 примерах. Все эти кандидаты — NO_GO.

Windows RSS/latency не выдаются за ресурсный допуск VPS. Multi-profile/soak проверяют выбранный BASELINE; не доказывают работу невыбранного reranker при 50 одновременных пользователях.
