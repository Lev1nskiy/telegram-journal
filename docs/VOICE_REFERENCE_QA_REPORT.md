# Voice Reference QA Report — 2.5.7.1 RC

## Корпус
200 уникальных синтетических OGG-фикстур и 200 уникальных эталонных расшифровок (`qa/voice_257/manifest.json`), 150 положительных и 50 отрицательных; все файлы проверены по SHA-256 и Ogg duration; аудио-ошибок: []. TTS-фикстуры использованы только для authoring, не как замена ASR.

## Reference-transcript pipeline (Text → Memory, реальный durable Voice job путь)
- Precision **1.0000**, Recall **1.0000**, FPR **0.0000**; TP/FP/FN/TN = 150/0/0/50;
- Voice/Text parity **200/200**; task_count_exact 150; errors [].
- Baseline 2.5.6.2: Precision 0.937107, Recall 0.993333, FPR 0.2.
- Критерий reference pipeline: Precision ≥0.95, Recall ≥0.90 — PASS. Durable Voice queue/retry/privacy/attestation тесты 2.5.6.1/2.5.7 сохранены в regression.

## Что НЕ проверено
Этот отчёт подтверждает только обработку готовых эталонных транскриптов через Voice job → Memory. Он **не** подтверждает качество реального ASR (Audio → ASR → Text) и WER/CER; см. VOICE_REAL_ASR_REPORT.md — `NOT_VERIFIED`.
