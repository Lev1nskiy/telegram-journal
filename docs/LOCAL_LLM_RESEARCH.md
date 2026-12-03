# Исследование локальных моделей

Проверены первичные карточки и метаданные файлов; в intelligence_models.json закреплены repository, revision, filename, license, размер и SHA-256. selected=null: production-модель не выбрана.

| Кандидат | Лицензия | Проверяемый формат | Статус |
|---|---|---|---|
| Qwen3.5 0.8B | Apache 2.0 | GGUF Q4_0, 563036064 байта | Реальный CPU benchmark |
| Qwen3 0.6B | Apache 2.0 | GGUF Q8_0, 639446688 байт | Реальный CPU benchmark |
| Qwen3.5 2B | Apache 2.0 | GGUF Q4_K_M, 1280835840 байт | Реальный CPU benchmark |
| SmolLM2 1.7B Instruct | Apache 2.0 | GGUF Q4_K_M, 1055609536 байт | Реальный CPU benchmark |
| Qwen3 1.7B | Apache 2.0 | Официальный GGUF Q8_0, 1834426016 байт | Метаданные проверены; отдельный запуск |
| Gemma3 1B IT | Gemma | Официальные веса с условиями доступа | Не загружена; условия не принимались автоматически |

Q4_K_S/Q5_K_M/Q6_K/Q8 не объявляются доступными для любой модели по аналогии с другой. В официальном ggml-org 0.8B проверены Q4_0 и Q8_0; это не Q4_K_M. Сравнение всех квантований на равном корпусе ещё не завершено. Размер файла не равен RAM; mmproj/vision для текстовых задач не загружались.

Выбран исследовательский backend llama.cpp b12939: CPU, проверяемый GGUF, schema-constrained JSON, явный контекст/потоки и Unix socket. Ubuntu-архив SHA eebe8be35ecdb31d4c34ee1c80bcc3e8b197c5373874a37818e170d60679cdd6. Windows-архив SHA 68a6b1fa1c3ed2ee6e0944fb2b377b6f751c6f6942d45d12ba186773332978be. Последний GitHub release v1.1.0 оказался указателем; бинарные файлы закреплены по b12939, не latest.

ONNX Runtime GenAI поддерживает генеративные семейства, но требует совместимого экспорта и отдельной проверки конкретной архитектуры/квантования. Нынешний ONNX E5 остаётся embedding-провайдером поиска и не заменяет generative LLM. Ollama поддерживает JSON schema, однако добавляет управляющий daemon/model lifecycle; его фактический расход и качество в этом комплекте не измерены. Поэтому утверждения о превосходстве llama.cpp над ними нет; преимущество текущего выбора — проверенный минимальный интерфейс исследования. Альтернативный backend benchmark — NOT VERIFIED.

Первичные источники: [Qwen3.5 0.8B](https://huggingface.co/Qwen/Qwen3.5-0.8B), [GGUF 0.8B](https://huggingface.co/ggml-org/Qwen3.5-0.8B-GGUF), [Qwen3 0.6B](https://huggingface.co/Qwen/Qwen3-0.6B-GGUF), [Qwen3 1.7B](https://huggingface.co/Qwen/Qwen3-1.7B-GGUF), [Qwen3.5 2B](https://huggingface.co/Qwen/Qwen3.5-2B), [GGUF 2B](https://huggingface.co/unsloth/Qwen3.5-2B-GGUF), [SmolLM2](https://huggingface.co/HuggingFaceTB/SmolLM2-1.7B-Instruct-GGUF), [Gemma3](https://huggingface.co/google/gemma-3-1b-it), [llama.cpp server](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md), [ONNX GenAI](https://github.com/microsoft/onnxruntime-genai), [Ollama schema](https://ollama.com/blog/structured-outputs).
