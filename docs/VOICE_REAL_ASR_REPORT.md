# Voice Real ASR Report — 2.5.7.1 RC

## Статус: NOT_VERIFIED (внешний блокер)

Реальный Groq ASR Live QA в 2.5.7.1 не выполнялся. Причины:
- владелец не подтвердил в этой задаче наличие действующего API-ключа/разрешение на внешние запросы и актуальные бесплатные лимиты;
- не подтверждены текущая политика обработки данных Groq, ZDR/операторская аттестация для требуемого режима;
- privacy gate не ослаблялся; использование TTS/espeak-ng как замены ASR запрещено.

## Что не измерено
- Audio → ASR → Text: WER, CER, ASR latency для реального распознавания;
- Audio → ASR → Memory: End-to-End Precision/Recall на реальном ASR;
- acoustic-качество/шумы/быстрая речь на реальных запросах.

## Сохранённые гарантии
- Архитектура Voice Recovery 2.5.6.1/2.5.6.2/2.5.7 сохранена: attestation/ZDR/free-tier checks, circuit breaker, bounded durable queue, privacy gate, отсутствие утечек/бесконечных ретраев подтверждены mock/security тестами и regression.
- Reference pipeline PASS (см. VOICE_REFERENCE_QA_REPORT.md) не выдаётся за реальный ASR.

## Минимальное действие владельца
Подтвердить условия бесплатного Groq/ZDR/attestation и разрешить внешние синтетические голосовые запросы в пределах лимитов; после этого выполнить `ops/voice_real_qa.py` по плану LIVE_QA_PLAN.md и зафиксировать WER/CER/End-to-End метрики. До этого реальный ASR остаётся `NOT_VERIFIED`.
