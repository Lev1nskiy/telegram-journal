# Реальная проверка Groq ASR — 2.5.6.1 RC

Статус реального провайдера для финального SHA 2.5.6.1 RC: **NOT_VERIFIED до
выполнения owner-run deployment/QA**. Автоматические gates используют
синтетические fixtures и mock-транспорт; реальные голосовые владельца и
production-переписка не передаются.

## 1. Как выполняется реальная проверка в 2.5.6.1

В состав hotfix входит `ops/voice_real_qa.py`, запускаемый в составе
контролируемого deployment-скрипта после установки кода и штатного обновления
operator-attestation (или вручную владельцем). Он:

1. читает `/etc/telegram-journal/voice.env` как root, проверяет права 0600 и
   владельца root; ключ не печатает, не копирует и не передаёт в отчёт;
2. проверяет доступность через `evaluate_voice_availability` (состояние
   `AVAILABLE`, privacy-гейты и ZDR подтверждены);
3. вызывает официальный `GET https://api.groq.com/openai/v1/models`
   (`GroqASRProvider.list_models()`) и убеждается, что выбранная модель
   (`whisper-large-v3-turbo`) активна и доступна ключу;
4. отправляет ровно один синтетический OGG-fixture из репозитория
   (`nlp/voice/instruction.ogg`), без реальных голосовых, без `prompt`, URL и
   идентификаторов;
5. проверяет `transcript_quality`, язык и наличие ожидаемого слова, а также
   заголовки `x-ratelimit-limit-requests/remaining/reset`; если наблюдаемый
   RPD-лимит выше Free cap (100), проверка завершается `FAILED` и требует
   повторного подтверждения владельцем;
6. записывает только обезличенные агрегаты: latency, quality, language,
   length/hash префикса текста, observed rate limit, model availability.
   Ключ, полный текст и пользовательские данные не сохраняются.

Запуск вручную (после установки и `confirm`):

```bash
sudo /opt/journal-runtime-2.5.6.1/bin/python -I \
  /opt/telegram-journal-releases/2.5.6.1/ops/voice_real_qa.py \
  --stage /opt/telegram-journal-releases/2.5.6.1 \
  --output /home/journaladmin/rc2561-voice-real-qa.json
```

Ожидаемый результат: `status=PASS`, `model_available=true`,
`availability_state=AVAILABLE`, `quality=GOOD`/`ACCEPTABLE`, `accepted=true`,
`observed_rate_limit.limit_requests <= 100`, `secret_printed=false`,
`real_user_audio_sent=false`.

## 2. Историческая диагностика (не является QA 2.5.6.1)

2026-12-16 на production 2.5.6 RC (`3c16574`) ранее был выполнен
диагностический запрос с синтетическим файлом `nlp/voice/instruction.ogg`
(SHA-256 `af7d8e9d…`):

- latency: 293.6 ms;
- quality: `GOOD`;
- language: `Russian`;
- результат: синтетическая фраза распознана;
- при этом `production_availability` был
  `FREE_TIER_AND_ZDR_CHECK_REQUIRED` (TTL истёк), то есть запрос выполнялся
  диагностическим скриптом с отдельной свежей конфигурацией и не менял
  operator-attestation.

Этот результат полезен только как историческая диагностика сети/ключа на
2.5.6 RC и **не доказывает** ZDR, Free Plan, отсутствие payment method или
работоспособность финального 2.5.6.1 до выполнения owner-run QA.

## 3. Статусы

| Проверка | Статус |
|---|---|
| Mock provider: классификация ошибок, retry, quality, breaker, `list_models`, rate-limit headers | PASS (см. QA_2561) |
| Синтетический OGG fixture в тестах | PASS |
| Реальный Groq ASR на 2.5.6.1 после attestation | **NOT_VERIFIED** до owner-run скрипта |
| Реальный Telegram Live QA владельцем | **NOT_VERIFIED** |
| ZDR / Free Plan / отсутствие payment method | Только подтверждение владельца через `ops/voice_attestation.py` |

После реального owner-запуска результаты фиксируются отдельно без секретов и
пользовательских данных; до этого статус остаётся `NOT_VERIFIED`.
