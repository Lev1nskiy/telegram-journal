# Synthetic Memory V2

Воспроизводимые `tools/build_memory_v2.py`, `tools/train_memory_v2.py`, `tools/compare_memory_245.py`. Runtime не требует sklearn. Содержимое синтетическое, CC0-1.0; частные сообщения/идентификаторы не использовались. Корпус factored, не 21000 независимо написанных живых реплик; семантические construction families целиком принадлежат одному split. Дополнительная тысяча примеров неопределённого намерения имеет отдельные families.

Safe gzip JSON содержит только словари/IDF/коэффициенты, SHA — model.sha256; никакого pickle/joblib. Stage-A кандидат обучен и оценён, но не выбран для свободного production admission: не доказал преимущества по validation. Runtime использует морфологию/семантический gate и прежнюю ограниченную модель за обязательными исключениями. Это не заявление о дообучении ASR.

`comparison.json` — сравнение функций версий на одном synthetic corpus. `runtime-validation.json` — реальные Runtime/SQLite/Memory с эмулятором Telegram, 1000/5000/10000 сообщений. Сохранены первоначальные результаты hardening: эти данные уже development/regression, не нетронутый holdout. `voice-emulator-benchmark.json` — Ogg + HTTPX mock + quality/Memory, не реальная транскрибация.
