# Voice Intelligence Report 2.5.7 RC

## Сохранённая архитектура

- Dedicated durable Voice queue, провайдер Groq ASR с классификацией ошибок/лимитов, `VoiceCircuitBreaker` (CLOSED/OPEN/HALF_OPEN), `voice_availability` с состояниями (`AVAILABLE`, `ATTESTATION_REQUIRED`, `PRIVACY_BLOCKED`, …), событийная attestation policy v2 без календарного TTL, эффективные Free-лимиты `10/100/1800/7200`, очистка временных файлов и bounded retry/backoff сохранены.
- Расшифровка голосового сообщения после завершения durable job передаётся в тот же Memory pipeline (`source_type="voice"`), что и текст; контекстные уточнения голос↔текст поддерживаются `CrossMessageContext` и Memory 2.0.
- В 2.5.7 изменения памяти и temporal применяются к voice-транскриптам автоматически (тот же `decide`/`decide_many`); новых платных сервисов, обхода consent/ZDR или ослабления privacy-гейтов нет.

## Проверки и разделение областей

| Область | Статус | Доказательство |
|---|---|---|
| 200 синтетических OGG (espeak-ng TTS + Opus) | PASS | `qa/voice_quality_257.py`, manifest SHA-256 `f5c45b60705abd9c2d69f45db165a5de8991112c7d294bf6bc29e2f85703f2fc` (file `f5c45b60705abd9c2d69f45db165a5de8991112c7d294bf6bc29e2f85703f2fc`), 200/200 SHA/duration OK |
| Эталонные расшифровки → durable Voice job → Memory | PASS | Precision 1.000000, Recall 1.000000, FPR 0.000000, parity 200/200 |
| Baseline 2.5.6.2 на тех же эталонных расшифровках | PASS comparison: Precision 0.937107, Recall 0.993333, FPR 0.200000 | A/B в `voice-quality-257.json` |
| Mock/провайдер/очередь/attestation/приватность | PASS | существующие 629 тестов Voice Recovery 2.5.6.1 + `qa/test_voice_*_2561.py` в регрессе |
| Реальный Groq ASR (WER/CER) | **NOT_VERIFIED** | внешний запрос не выполнялся в локальной zero-cost среде; нужен owner-run `ops/voice_real_qa.py` и действующие условия |
| Полный acoustic pipeline ASR→Memory | **NOT_VERIFIED** | не выдаётся за проверенный; отдельно проверена только часть «эталонная расшифровка→Memory» |
