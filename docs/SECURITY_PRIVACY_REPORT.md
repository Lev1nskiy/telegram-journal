# Технический аудит приватности и жизненного цикла данных (2.5.6.1)

Дата: 2026-12-17. Документ является техническим аудитом, **не юридическим
заключением**; юридические вопросы требуют отдельной оценки владельца/
юриста. Production не изменялся.

## 1. Категории данных, источники, обработка, хранение, получатели, удаление

| Данные | Источник | Назначение | Где хранятся | Получатели | Retention | Удаление/отзыв | Защита |
|---|---|---|---|---|---|---|---|
| Business-переписка, версии, вложения | Telegram Business Updates | архив/поиск/экспорт | profile SQLite `ja_*` (Fernet), HMAC scope/identity | только владелец профиля; файлы по запросу | обычно 30 дней (или 1–365 по offer/legacy policy), лимиты 60k сообщений/50k версий/128MiB медиа | `/archive_delete ID`, expiry cleanup, triggers; ранее отправленное/backups не отзываются | profile key, HMAC, protected/ephemeral redaction, access re-check |
| Задачи/напоминания/контекст | текст/голос разрешённого диалога | Task Manager/утренняя сводка | profile SQLite `jm_*` (Fernet); HMAC sources | владелец профиля | deadline/retention источника; max 200 active; tombstones до 30d/deadline | `/task_delete`, reject, clear_all_tasks + watermark/tombstones, `/archive_delete`, expiry | owner/chat/cid/access checks, encrypted payload, no text in logs |
| Голосовые задания/расшифровки | voice Business-сообщение | Groq ASR → Memory/Task | `jv_jobs`, `js_transcripts` в profile SQLite (Fernet); `voice-control.sqlite3` — только счётчики/слоты/метаданные без ключа | Groq (`api.groq.com`, только аудио-байты без истории/ID/file_url) при действующей attestation | job_ttl до 3600с; transcript/version до retention | cleanup/expire, `/archive_delete`/revoke, delete source → trigger удаляет transcript/index | attestation Free/ZDR fail-closed, caps, circuit breaker, no key logging |
| Story Insights профиль/сессии/просмотры | официальный Telegram QR-вход | мониторинг собственных историй | отдельный `/var/lib/telegram-journal-stories/profiles.sqlite` (AES-GCM, AAD owner+bot) | только Telegram API; не входит в application backup и не передаётся LLM | активный watch; временные confirm 300с/qr 100с; снимки ограничены бюджетом | `/stories_off`, отзыв согласия, `log_out`, удаление профиля; `erase_subject`; нет профиля без согласия | QR only, owner ID equality, no password collection, AEAD owner binding |
| Согласия Story | нажатие кнопки владельцем | юридическая фиксация | Vault `consents` (AES-GCM) | только владелец/оператор по обращению | бессрочно до отзыва/обновления версии | `revoke_consent`, `erase_subject` | версии/хэши документов, owner binding |
| Broadcast-кампании/доставки | админ Telegram/Release Notes | объявления | `jb_*` центральная/профильные БД; подписанные deployment events | Telegram API только получателям-владельцам, прошедшим eligibility | кампании до 10000, доставки до 200000, отчёты | cancel/pause/skip, retention лимиты; нет массовой отправки без admin confirm/preview | admin allowlist, private admin chat, idempotency, no archive/file URLs |
| Секреты (BOT_TOKEN, GROQ_API_KEY, story key/api_hash) | владелец/root | доступ к API | root-only env/файлы; keys в HOME/.telegram-journal-keys | не передаются третьим лицам; Groq получает Authorization header | ротация по инциденту | не в Git/логах/чатах | 0600/0700, fail-closed checks, secret scan PASS |
| Опер. метаданные/health | runtime | диагностика/recovery | центральная SQLite (шифрованные state), `.journal-health.json` 0600, journald | оператор VPS | health 5с обновление; inbox 24ч; trace 4096 | expiry/cleanup; логи не содержат текста/ключей | минимизация, фиксированные reason codes |
| Backup | root backup script | disaster recovery | `/var/backups/telegram-journal/application-*.tar.gz.age` | age recipient (владелец) | согласованный срок хранения (нужна политика) | вручную владельцем/ротация | age encryption, SQLite integrity/key validation, root 0600/0700 |

## 2. Согласованность кода и заявлений о приватности

- `/privacy`, `/consent`, `/archive_privacy`, `/voice_status`, Story
  documents и пользовательские предупреждения соответствуют фактическим
  потокам: Voice передаёт только аудио при действующей Free/ZDR
  attestation; внешний LLM отключён по умолчанию; Story не передаёт сессии
  в LLM и не использует серверный пароль/2FA.
- Protected/ephemeral/paid-контент минимизируется в `minimize`, не
  сохраняется как текст/file_id в архиве и не скачивается обычным архивом;
  `Vm`/МТProto скрытые viewers не деанонимизируются: Story использует
  только официальный просмотр собственных историй, недоступная карточка
  учитывается численно без сохранения личности; исчезновение записи
  трактуется как «просмотр исчез», без утверждения причины.
- Удаление исходного сообщения в Telegram не удаляет уже сохранённую
  архивную копию автоматически; это явно отражено в `/archive_privacy`,
  `PRIVACY.md` и `TELEGRAM_NATIVE_ACCESS.md`. `/archive_delete` удаляет
  профильные записи/кэш/очереди/задачи, но не отзывает уже доставленные
  сообщения и не удаляет старые age backups — ограничение задокументировано.
- Согласие Story проверяется в `confirm_login` и фоновом `_process`;
  отзыв согласия переводит в `revoke` и выполняет `log_out`.
- При отзыве Business-подключения `cancel_connection` отменяет scoped
  очередь/контакты/поиск; активные проверки доступа выполняются повторно
  перед выдачей.

## 3. Остаточные вопросы (требуют владельца/юриста)

1. Правовые основания обработки Business-переписки, сроки хранения,
   трансграничная передача Groq (ASR) и допустимость Free Plan/ZDR для
   конкретной юрисдикции/152-ФЗ.
2. Политика хранения и удаления age-резервных копий (сейчас backup
   шифруется, но автоматический retention не задан).
3. Уведомление субъектов/политика конфиденциальности для пользователей
   бота в целом (Story-документы существуют отдельно).
4. Условия Telegram Business/Stories и ответственность оператора за
   archival copies удалённых сообщений.
5. Нужно ли ограничивать регистрацию профилей/географию/аудиторию —
   продуктовое и юридическое решение.

## 4. Технические ограничения приватности

- Root VPS технически может читать ключи/БД в процессе работы; Fernet/
  AES-GCM защищают backup/диск и разграничивают профили, но не являются
  защитой от root.
- Метаданные (число профилей, user_id реестр, размеры очередей, health)
  доступны оператору; содержимое сообщений/ключи не пишутся в health/logs.
- HTTP Bot API не предоставляет recipients/исключения чатов; отзыв
  отдельного чата без события Telegram не может быть мгновенно обнаружен.
  Это ограничение модели доступа, а не ошибка кода.
