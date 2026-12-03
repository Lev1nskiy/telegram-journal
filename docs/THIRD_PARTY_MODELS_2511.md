# Источники моделей исследования

- Qwen GGUF: Apache-2.0; pins и размеры в intelligence_models.json. https://huggingface.co/Qwen/Qwen3-0.6B-GGUF и https://huggingface.co/ggml-org/Qwen3.5-0.8B-GGUF .
- mMARCO MiniLM: Apache-2.0, официальный ONNX export https://huggingface.co/cross-encoder/mmarco-mMiniLMv2-L12-H384-v1 .
- BGE v2-m3: Apache-2.0 upstream https://huggingface.co/BAAI/bge-reranker-v2-m3 ; закреплённый community ONNX export https://huggingface.co/onnx-community/bge-reranker-v2-m3-ONNX . Независимая equivalence conversion не подтверждена.
- Qwen3 Reranker 0.6B Q8: Apache-2.0, ggml-org conversion https://huggingface.co/ggml-org/Qwen3-Reranker-0.6B-Q8_0-GGUF .
- E5: MIT, исходный pinned registry search_models.json. Специализированная head обучалась отдельно, encoder не менялся.

Скачанные GGUF/ONNX веса не включены в Git и review archive. None selected означает отсутствие автоматической установки/активации. Исследованная возможность RuBERT-tiny2 (MIT) не скачивалась/не измерялась и не выдаётся за выполненный benchmark.
