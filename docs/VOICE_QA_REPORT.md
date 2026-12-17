# Voice QA Report 2.5.7 RC

## Корпус

- 200 уникальных синтетических голосовых примеров: `qa/voice_257/V257-0001.ogg` … `V257-0200.ogg`, манифест `qa/voice_257/manifest.json` SHA-256 `f5c45b60705abd9c2d69f45db165a5de8991112c7d294bf6bc29e2f85703f2fc` (содержит id, reference transcript, role, expected_task/expected_tasks, category, duration, sha256, origin=synthetic Russian espeak-ng; license CC0-1.0).
- Все 200 OGG проверены локально: файл присутствует, SHA-256 совпадает, длительность 0.352–3.554 с (median 1.779 с), ошибок 0.
- Покрытие: 70 imperative, 25 polite request, 20 reminder, 15 owner commitment, 10 multitask, 10 hard-positive, 50 отрицательных (optative/greeting/emotional/question/discourse/idiom/quote/hypothetical/reported/third-party).

## Метрики (эталонные расшифровки → реальный durable Voice job → Memory)

| Метрика | 2.5.7 RC | Порог | Baseline 2.5.6.2 | Δ |
|---|---:|---:|---:|---:|
| Cases | 200 | ≥200 | 200 | — |
| Precision | **1.000000** | ≥0.95 | 0.937107 | 0.062893 |
| Recall | **1.000000** | ≥0.90 | 0.993333 | 0.006667 |
| FPR | 0.000000 | — | 0.2 | -0.2 |
| TP/FP/FN/TN | 150/0/0/50 | — | 149/10/1/40 | — |
| Task count exact | 150/200 | — | 147/200 | — |
| Voice/Text parity | 200/200 | 200/200 | — | — |

- `quality_gate = PASS`. Аудиофикстуры созданы offline TTS (espeak-ng) и Opus; это синтетика, не реальные записи и не локальный ASR.
- **NOT_VERIFIED:** реальный Groq ASR Live QA, WER/CER (внешний запрос не выполнялся; espeak-ng — TTS, не ASR), полный acoustic ASR→Memory. Mock-тесты провайдера/очередей подтверждают только контракт ошибок/восстановления и не подменяют реальный ASR. Для реальной проверки владелец запускает `ops/voice_real_qa.py` при действующих Free/ZDR attestation и лимитах.
