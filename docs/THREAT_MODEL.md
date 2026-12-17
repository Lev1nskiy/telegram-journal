# Модель угроз Telegram Journal 2.5.6.1+ (security-hardening)

Дата: 2026-12-17. Методологии: STRIDE, OWASP ASVS/Top 10/API/LLM Top 10,
MITRE CWE, NIST SSDF, принципы Zero Trust, Defense in Depth, Least Privilege,
Fail Secure, Privacy by Design. Документ описывает технические границы; он не
является юридическим заключением.

## 1. Активы

| Актив | Где хранится/обрабатывается | Критичность |
|---|---|---|
| Переписка Business-диалогов, версии, вложения | Зашифрованные profile SQLite (`ja_*`), ключи в `HOME/.telegram-journal-keys` | Критическая |
| Задачи, напоминания, контекст, память | Зашифрованные `jm_*`, outbox `queue` | Высокая |
| Голосовые: аудио, расшифровки, квоты | `jv_jobs`, `js_transcripts`, `voice-control.sqlite3`; аудио временно передаётся Groq | Высокая |
| Story Insights | Отдельный AES-GCM `Vault` (`/var/lib/telegram-journal-stories/profiles.sqlite`) | Критическая |
| BOT_TOKEN, GROQ_API_KEY, story key/api_hash, age-получатель | root-owned env/файлы/credentials; не в Git | Критическая |
| Релизные артефакты, манифест, deployment receipts | `/opt`, `/var/lib/telegram-journal-deployments`, Git | Высокая |
| Broadcast-кампании и аудитория | `jb_*` в центральной/профильных БД, подписи deployment events | Высокая |
| Операционные метаданные (user_id реестр, health, логи) | Центральная SQLite, `.journal-health.json`, journald | Средняя |

## 2. Нарушители и доверительные границы

| Нарушитель | Точка входа | Предпосылки | Что защищает | Остаточные меры |
|---|---|---|---|---|
| Неавторизованный пользователь Telegram | личный чат бота, callback | знает username бота | чужие профили, админ-команды | `private_sender`, регистрация только по личному сообщению, owner-команды, admin allowlist |
| Пользователь другого профиля | свой профиль, callback | валидный Telegram ID | архивы/задачи/файлы/Story первого профиля | отдельный SQLite/ключ/HMAC scope на owner; callback token + owner + chat + revision |
| Злоумышленник с чужим Business-диалогом | Business Update от собеседника | подключённый диалог | очередь ingress, задачи, архив | проверка `valid_connection`, policy/cid, владелец команды только private owner; исправлено в TJ-SEC-2026-001 |
| Контролирующий входящие сообщения | текст/подпись/файлы/голос | отправка в разрешённый диалог | задачи, архив, LLM, Voice | ограничения длины, eligibility/exclusions, prompt-injection контракт, owner-only команды, шифрование |
| Доступ к Telegram-аккаунту | сообщения владельца боту | угон аккаунта | ключи, сессии, админ-функции | нет паролей в чате/терминале, QR только official, Story logout/revoke, admin env allowlist |
| Скомпрометированный API-ключ | Groq/Telegram | утечка секрета | данные, лимиты | ключи только в защищённых файлах, не логируются, fail-closed attestation, 401 latch, ротация по инциденту |
| Скомпрометированная зависимость / Actions | pip/GitHub Actions | подмена пакета/тега | релиз и данные | lock-файлы, SBOM, pip-audit, pin Actions на 40-hex SHA, `persist-credentials: false`, `contents: read` |
| Скомпрометированный VPS/root | локальный доступ | root или запись в app | всё, кроме внешних копий | шифрование Fernet/AES-GCM, age backup, root-owned пути, systemd hardening; root не защищён от самого себя |
| Случайная ошибка администратора | деплой/rollback/команды | sudo | production | stage/manifest/checksum gates, backup до stop, safe rollback, preflight/health/recovery, отказ от автоматических destructive действий |

### Карта потоков данных

1. Telegram Bot API `getUpdates` (TLS, без redirects) → `Runtime.ingest`:
   структурная валидация → минимизация protected/ephemeral → шифрование
   `jr_inbox` (лимит 10000/32 MiB/24 ч) → cursor.
2. Ingress → `Accounts/route`: private owner / callback (bot origin + owner) /
   Business connection (GET + `valid_connection` + registry HMAC) → owner lock
   → профиль (primary или `accounts-<bot>/journal-<bot>-<owner>.sqlite3`).
3. Профиль: `DialogArchive` (Fernet, HMAC scope/identity), `TaskMemory`
   (Fernet, tombstones/watermark), `DeepSearch` (локальные ONNX/lexical,
   зашифрованный индекс), `VoiceProfile` (Fernet job, Groq только аудио),
   `JournalUI` (Fernet session, callback token), `Story Vault` (AES-GCM).
4. Outbox `queue`: проверка owner/scope/expiry/access → `AsyncTelegram`
   HTTPS без redirects → Telegram API; ambiguous delivery → UNKNOWN, не retry.
5. Backup: root snapshot SQLite (read-only backup API, integrity/key decrypt
   check) + app/config/keys → age public recipient.
6. Deployment: exact SHA/manifest/kit → backup → stop → install/migrate →
   attestation/voice QA → health/recovery → signed `DEPLOYMENT_VERIFIED`
   (только при разрешённом Live QA).

## 3. STRIDE-анализ по компонентам

| Компонент | Spoofing | Tampering | Repudiation | Info disclosure | DoS | Elevation |
|---|---|---|---|---|---|---|
| Telegram ingress | strict sender/chat/origin checks; malformed payload rejected | encrypted durable inbox; account_update dedupe | metrics/health без текста | minimize protected; owner partitioning | bounded inbox/queues/timeouts; исправлен crash на malformed | нет прямого пути к admin |
| Archive/Search/Export | owner + scope HMAC + access checks | HMAC revision/identity; archive integrity | audit counters/health | Fernet, restricted media, redaction, CSV formula guard | limits 60k/50k/16 MiB; scan window | read-only для чужих чатов |
| Tasks/Reminders | `task_allowed` owner+chat+deadline; callback revision | encrypted rows; tombstone/watermark/generation; old same-second replay blocked by tombstone, new simultaneous source allowed by contract | diagnostics counters | no message text in logs; jm_diagnostics aggregate | max active 200, queue/cleanup limits | LLM не мутирует БД |
| Voice | owner/chat/cid/policy/sender checks; attested availability | durable lease/attempts/optimistic valid; quota DB | metrics без текста/ID | only audio bytes to Groq; no file URLs/history | profile 20/global 200, RPM/RPD/audio caps, breaker | key/env fail closed |
| Story Vault | official QR only; owner ID equality; no password collection | AES-GCM AAD owner/bot; epoch commit | consent record/status | separate vault, encrypted, no LLM/backup | pacer/2 workers/row limits | server session deliberately limited to owner's stories |
| Broadcast | admin env allowlist, private admin chat, bot-origin callbacks | preview digest, revision, idempotent delivery ledger | stats/error categories | content only from admin; no archive/file URLs | max 10k recipients/20k queue/200k history | only admins |
| Deployment/CI | root-owned stage/scripts, exact SHA, Ed25519 event | manifest SHA256, archive ZIP comment, rollback descriptor | CI/evidence JSON, receipts | no tokens in logs, root-only token file | timeouts/bounded artifacts | root helper validates before executing |
| LLM (shadow/remote) | disabled by default; local socket UDS permissions | strict schema + quote validation + seal | metadata status only | allow-listed payload, no IDs/files/archive | timeout, output size, circuit, disabled default | LLM не имеет полномочий на действия |

## 4. Поверхность атаки (инвентаризация)

- **Telegram**: Bot API poll/send/getFile/getBusinessConnection, Business
  updates, команды, callback, inline keyboard, Story QR/Telethon.
- **Хранилища**: центральная SQLite, profile SQLite, `voice-control.sqlite3`,
  Story Vault, WAL/SHM, key-файлы, backup/age, `.journal-health.json`.
- **Файлы/медиа**: download `getFile` (path validation/NoRedirect), multipart
  upload (sanitized filename/suffix), archive ZIP/CSV (bounded, formula safe),
  документы Story/политики (base64).
- **Фоновые контуры**: Voice, Reminders/Memory, Deep Search/ONNX, Intelligence
  shadow, Broadcast automation, Recovery/canary, DeploymentInbox.
- **Ops/CI**: install/backup/migrate/rollback/receipt scripts, systemd unit и
  drop-ins, 33 workflow-файла, root policy/approval/credential files.
- **Сеть**: только `api.telegram.org`, `api.groq.com`, HuggingFace (только
  installer моделей), GitHub API (только optional evidence); входящих
  HTTP-портов нет (только SSH).

## 5. Ключевые сценарии и выводы

- **Межаккаунтная изоляция**: отдельные БД/ключи/HMAC scope на профиль;
  callback проверяет owner/private chat/bot/revision; после revoke выдачи и
  очередь чистятся. Новых подтверждённых IDOR/BOLA не найдено.
- **Prompt Injection**: текст Telegram — недоверенные данные; LLM-ответ
  проходит strict schema/цитаты и не имеет инструментов записи; hard
  exclusions сильнее LLM; внешний LLM отключён по умолчанию.
- **Privacy gates**: protected/ephemeral/paid контент минимизируется и не
  скачивается; Voice отправляет только аудио при действующей Free/ZDR
  attestation; Story без согласия не запускает QR/watch.
- **Остаточные риски**: root-компрометация, отсутствие жёсткой глобальной
  квоты регистраций, provider-side ZDR/биллинг не проверяются API, app
  directory на production остаётся writable для journal в рамках
  существующего контура; см. отчёты и `NOT_VERIFIED` в реестре находок.
