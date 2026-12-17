# Zero Cost Report — 2.5.7.1 RC

- Дополнительные расходы: **0 рублей**. Новых платных сервисов, API, embedding/LLM-провайдеров, БД, мониторинга, серверов или повышения тарифа VPS не подключено.
- Runtime-зависимости не добавлены: используются Python stdlib и существующие pinned-зависимости (`requirements.lock`, `requirements-nlp.lock`, `requirements-story.lock`); новый `search_relevance_gate.py` — pure Python (re/math/functools + существующие локальные модули).
- Модель: бесплатная локальная `intfloat/multilingual-e5-small` (MIT), revision и SHA-256 не менялись; загрузка весов только root-оператором из pinned HTTPS, runtime сетевых запросов не делает.
- Обработка: локальные CPU-вычисления, бесплатные GitHub Actions (ubuntu-24.04 hosted runner, без платных runners), локальные синтетические прогоны.
- Реальные Groq ASR-запросы в 2.5.7.1 не выполнялись (Voice real ASR — NOT_VERIFIED); бесплатный тариф не расходовался.
- Синтетические TTS-фикстуры использованы только для authoring; платные сервисы не задействованы.
