# Восстановление голосовых сообщений после 2.5.6.1 RC

Инструкция для владельца. Она не обходит privacy-гейты и не подменяет
подтверждение условий Groq: обновить attestation можно только после фактической
проверки консоли Groq.

## 1. Проверьте условия Groq вручную

Откройте `console.groq.com` под своей учётной записью и проверьте:

1. **Billing / Plan**: активен Free Plan, нет payment method и пополнения
   (или владелец осознанно принял другое решение отдельно).
2. **Settings → Data Controls**: включён Zero Data Retention (глобально или для
   inference/audio). Без ZDR провайдер может хранить операционные логи до 30
   дней.
3. **Settings → Limits**: лимиты соответствуют `10 RPM / 100 RPD / 1800 ASH /
   7200 ASD` для организации; модель `whisper-large-v3-turbo` (или выбранная
   `whisper-large-v3`) доступна.

Успешный запрос к API не доказывает ZDR/Free Plan. Не вводите ключ и не
пересылайте его в чат/отчёт. Если хотя бы один пункт не подтверждён — голосовые
остаются недоступными, это штатное поведение.

## 2. Обновите operator-attestation штатной командой

На VPS, из защищённой root-сессии (пароль sudo вводится только владельцем в
терминале; ключ не печатается):

```bash
sudo /opt/journal-runtime-2.5.6.1/bin/python -I \
  /opt/telegram-journal-releases/2.5.6.1/ops/voice_attestation.py confirm \
  --confirm-free-tier --confirm-zdr --confirm-no-payment-method \
  --source "console.groq.com Billing + Data Controls + Limits checked by owner, 2026-12-17" \
  --confirmed-by owner
```

Перед этим можно посмотреть текущее состояние без изменений:

```bash
sudo /opt/journal-runtime-2.5.6.1/bin/python -I \
  /opt/telegram-journal-releases/2.5.6.1/ops/voice_attestation.py status
```

Скрипт:

- проверяет `/etc/telegram-journal/voice.env` (провайдер `groq`, язык `ru`,
  модель из разрешённых, `VOICE_ENABLED`, ключ присутствует);
- не вызывает Groq, не печатает и не копирует `GROQ_API_KEY`;
- атомарно записывает `VOICE_FREE_TIER_VERIFIED_AT` (текущее время) и
  `VOICE_ZDR_VERIFIED=1` с сохранением прав 0600;
- создаёт/обновляет sidecar `/etc/telegram-journal/voice-attestation.json`
  (только метаданные проверки, без секретов);
- проверяет, что строка ключа осталась байт-в-байт прежней.

Не редактируйте `voice.env` вручную и не выставляйте `VOICE_ZDR_VERIFIED=1`
без фактической проверки. `--force` не требуется при штатном обновлении.

## 3. Проверьте production после обновления

1. Перезапуск службы не требуется для чтения нового файла, но если служба
   держит старую конфигурацию — выполните штатный `sudo systemctl restart
   telegram-journal.service` только в рамках согласованного окна.
2. В Telegram отправьте `/voice_status` (только владелец профиля). Ожидается
   состояние «Голосовые доступны» и срок подтверждения.
3. Отправьте `/runtime_status` и убедитесь, что `subsystem_status.voice` не
   `DEGRADED`, причина не `FREE_TIER_AND_ZDR_CHECK_REQUIRED`.
4. Проверьте, что старые лимиты в `voice.env` (`18/1800/6480/25920`) не мешают:
   код применяет `10/100/1800/7200` автоматически; менять файл не нужно.
5. Отправьте одно синтетическое голосовое в разрешённый диалог и убедитесь, что
   задача создаётся так же, как из текста (см.
   [VOICE_REAL_PROVIDER_QA_2561.md](VOICE_REAL_PROVIDER_QA_2561.md)).

## 4. Если голосовые остаются недоступны

- `/voice_status` и `/runtime_status` показывают состояние и действие:
  `ATTESTATION_REQUIRED/EXPIRED`, `PRIVACY_BLOCKED`, `AUTH_FAILED`,
  `MODEL_UNAVAILABLE`, `RATE_LIMITED`, `QUOTA_EXHAUSTED`,
  `PROVIDER_UNAVAILABLE`.
- При `AUTH_FAILED` проверьте действующий ключ в защищённом `voice.env` (не
  пересылайте его); при необходимости обновите ключ владельцем.
- При `MODEL_UNAVAILABLE` проверьте доступность модели в консоли Groq.
- При `RATE_LIMITED`/`QUOTA_EXHAUSTED` дождитесь окна лимита; задания в
  `WAITING_FOR_QUOTA` не теряются и обработаются автоматически.
- При `PRIVACY_BLOCKED` не отключайте проверки: проверьте `VOICE_ASR_PROVIDER`,
  `VOICE_ASR_MODEL`, `VOICE_ASR_LANGUAGE`, `VOICE_ZDR_VERIFIED`.
- Основные функции Journal (архив, текст, задачи, напоминания) продолжают
  работать. Для возврата кода используйте [ROLLBACK_GUIDE.md](ROLLBACK_GUIDE.md).

## 5. Что не делать

- Не передавать реальные голосовые сообщения и не публиковать ключ/токены/ID.
- Не включать платный Groq/Developer tier и внешний LLM без отдельного решения
  владельца.
- Не отключать `VOICE_ZDR_VERIFIED`/TTL и не подделывать `voice-attestation.json`.
- Не запускать массовые объявления и не создавать `DEPLOYMENT_VERIFIED` до
  завершения Live QA и отдельного решения владельца.
