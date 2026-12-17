# Восстановление и эксплуатация голосовых сообщений 2.5.6.1 RC

Инструкция для владельца. Она не обходит privacy-гейты и не подменяет
подтверждение условий Groq. Политика подтверждения v2 — событийная, без
еженедельного TTL; историческое обоснование —
[ATTESTATION_AUDIT_2561.md](ATTESTATION_AUDIT_2561.md).

## 1. Когда нужно подтверждение

Подтверждение условий Groq требуется:

- при первом включении Voice или обновлении со старой политики (env без
  `VOICE_ATTESTATION_POLICY=2`);
- если изменились настройки `provider`, `model`, `language` или версия
  политики/лимитов (`ATTESTATION_SCOPE_CHANGED` / `ATTESTATION_POLICY_REVIEW_REQUIRED`);
- если runtime обнаружил заголовок Groq `x-ratelimit-limit-requests` выше
  Free Plan (100 RPD) — `PROVIDER_CONDITIONS_REVIEW_REQUIRED`;
- если владелец сам решил перепроверить консоль.

Каждую неделю подтверждение обновлять **не нужно**. Подтверждение не
продлевается автоматически; оно действует до существенного изменения условий.

## 2. Проверьте условия Groq вручную при подтверждении

Откройте `console.groq.com` под своей учётной записью и проверьте:

1. **Billing / Plan**: активен Free Plan ($0), нет payment method и пополнения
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

## 3. Обновите operator-attestation штатной командой

На VPS, из защищённой root-сессии (пароль sudo вводится только владельцем в
терминале; ключ не печатается):

```bash
sudo /opt/journal-runtime-2.5.6.1/bin/python -I \
  /opt/telegram-journal-releases/2.5.6.1/ops/voice_attestation.py confirm \
  --confirm-free-tier --confirm-zdr --confirm-no-payment-method \
  --source "console.groq.com Billing + Data Controls + Limits checked by owner, 2026-12-17" \
  --confirmed-by owner
```

Текущее состояние без изменений:

```bash
sudo /opt/journal-runtime-2.5.6.1/bin/python -I \
  /opt/telegram-journal-releases/2.5.6.1/ops/voice_attestation.py status
```

Скрипт:

- проверяет `/etc/telegram-journal/voice.env` (провайдер `groq`, язык `ru`,
  модель из разрешённых, `VOICE_ENABLED`, ключ присутствует);
- не вызывает Groq, не печатает и не копирует `GROQ_API_KEY`;
- атомарно записывает `VOICE_FREE_TIER_VERIFIED_AT`, `VOICE_ZDR_VERIFIED=1`,
  `VOICE_ATTESTATION_POLICY=2` и `VOICE_ATTESTATION_SCOPE` с сохранением прав
  0600;
- создаёт/обновляет sidecar `/etc/telegram-journal/voice-attestation.json`
  (метаданные проверки и scope, без секретов);
- проверяет, что строка ключа осталась байт-в-байт прежней;
- повторный запуск с теми же данными возвращает `UNCHANGED`; параметр
  `--ttl-days` отклоняется как устаревший.

Не редактируйте `voice.env` вручную и не выставляйте `VOICE_ZDR_VERIFIED=1`
без фактической проверки.

## 4. Проверьте production после обновления

1. Если служба уже работает со старой конфигурацией — выполните штатный
   `sudo systemctl restart telegram-journal.service` только в рамках
   согласованного окна (deployment-скрипт обновляет attestation до запуска
   службы, поэтому отдельный перезапуск не требуется).
2. В Telegram отправьте `/voice_status` (только владелец профиля). Ожидается
   состояние «Голосовые доступны»; срок действия не ограничен.
3. Отправьте `/runtime_status` и убедитесь, что `subsystem_status.voice` не
   `DEGRADED`, причина не `ATTESTATION_*`/`PRIVACY_BLOCKED`.
4. Проверьте, что старые лимиты в `voice.env` (`18/1800/6480/25920`) не мешают:
   код применяет `10/100/1800/7200` автоматически; менять файл не нужно.
5. Реальная проверка на синтетическом OGG (только root, ключ не печатается):

```bash
sudo /opt/journal-runtime-2.5.6.1/bin/python -I \
  /opt/telegram-journal-releases/2.5.6.1/ops/voice_real_qa.py \
  --stage /opt/telegram-journal-releases/2.5.6.1 \
  --output /home/journaladmin/rc2561-voice-real-qa.json
```

Скрипт проверяет официальный `GET /openai/v1/models`, отправляет только
`nlp/voice/instruction.ogg`, проверяет rate-limit заголовок и печатает только
обезличенные агрегаты (без ключа и текста переписки).

## 5. Если голосовые остаются недоступны

- `/voice_status` и `/runtime_status` показывают состояние и действие:
  `ATTESTATION_REQUIRED` (policy/scope/provider conditions),
  `PRIVACY_BLOCKED` (ZDR/конфиг/дата), `AUTH_FAILED`,
  `MODEL_UNAVAILABLE`, `RATE_LIMITED`, `QUOTA_EXHAUSTED`,
  `PROVIDER_UNAVAILABLE`.
- При `ATTESTATION_POLICY_REVIEW_REQUIRED`/`ATTESTATION_SCOPE_CHANGED` —
  проверьте условия Groq и выполните `confirm`.
- При `PROVIDER_CONDITIONS_REVIEW_REQUIRED` — провайдер сообщил лимит RPD выше
  Free Plan; проверьте `console.groq.com` (Billing/Limits/Data Controls),
  убедитесь в условиях Free/ZDR и выполните `confirm` с новой датой. Latch
  снимается только новым подтверждением, перезапуск его не сбрасывает.
- При `AUTH_FAILED` проверьте действующий ключ в защищённом `voice.env` (не
  пересылайте его); при необходимости обновите ключ владельцем.
- При `MODEL_UNAVAILABLE` проверьте доступность модели в консоли Groq.
- При `RATE_LIMITED`/`QUOTA_EXHAUSTED` дождитесь окна лимита; задания в
  `WAITING_FOR_QUOTA` не теряются.
- При `PRIVACY_BLOCKED` не отключайте проверки: проверьте `VOICE_ASR_PROVIDER`,
  `VOICE_ASR_MODEL`, `VOICE_ASR_LANGUAGE`, `VOICE_ZDR_VERIFIED`.
- Основные функции Journal (архив, текст, задачи, напоминания) продолжают
  работать. Для возврата кода используйте [ROLLBACK_GUIDE.md](ROLLBACK_GUIDE.md).

## 6. Что не делать

- Не передавать реальные голосовые сообщения и не публиковать ключ/токены/ID.
- Не включать платный Groq/Developer tier и внешний LLM без отдельного решения
  владельца.
- Не отключать `VOICE_ZDR_VERIFIED`, не подделывать `voice-attestation.json`
  и не пытаться «продлить» подтверждение без фактической проверки условий.
- Не запускать массовые объявления и не создавать `DEPLOYMENT_VERIFIED` до
  завершения Live QA и отдельного решения владельца.
