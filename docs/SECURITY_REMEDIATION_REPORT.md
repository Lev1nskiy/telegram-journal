# Отчёт об исправлениях безопасности (2.5.6.1 security-hardening)

Дата: 2026-12-17. Ветка: `opencode/security-hardening`.
База: `aaeae82b03f7459d23830505e24dd7257c3af161`.
Production не изменялся; все исправления находятся только в ветке и
покрыты синтетическими тестами.

## 1. Изменённые компоненты и исправления

### 1.1. `journal_runtime.py`

- Добавлена структурная валидация `valid_update(update)` и `_is_signed_int`:
  проверяет `update_id`, типы `message`/`callback_query`/
  `business_connection`/Business-событий, chat/sender/date/message_id,
  списки `message_ids`; неизвестные типы обновлений остаются безопасно
  отклоняемыми маршрутизатором.
- `minimize(value, _depth)` ограничивает глубину 12, устойчив к
  не-dict `chat`; protected/ephemeral redaction сохранён.
- `Runtime.ingest`:
  - malformed updates с валидным `update_id` не шифруются в очередь, но
    сдвигают cursor; невалидный `update_id` отбрасывается;
  - per-update лимит 512 KiB; ловятся `TypeError/ValueError/RecursionError`;
  - метрика `invalid_update`; backpressure-контракт сохранён;
  - `event` проверяется на dict, owner/lane/scope безопасно вычисляются.
- `Runtime.apply`: `revoked` вычисляется только для аутентифицированного
  private-сообщения владельца (`/archive_off`, `/archive_delete`) и для
  `/archive_revoke` от собеседника в его Business-чате; типы/bounds ID
  проверяются. Это закрывает подавление чужой очереди.

### 1.2. `journal_accounts.py`, `journal_access.py`

- `Accounts.private_sender` и `callback_sender` безопасны для не-dict
  message/query/chat/sender/origin; owner ID ограничен `0 < id < 2**63`;
  callback origin bot проверяется при переданном `bot_id`.
- `valid_connection` ограничивает `cid` длиной 1..256 и user_id диапазоном
  64-bit; сохраняет проверки `is_enabled`, `rights`, `user_chat_id`.

### 1.3. `journal_ui.py`, `memory_tasks.py`, `deep_search.py`,
`story_bridge.py`, `broadcast_admin.py`, `journal_broadcast.py`,
`control_plane.py`, `bot_22_experimental.py`

- `JournalUI.callback`: проверка типов query/message/from/chat; цифровые
  `version.*`, `page.*`, `file.*` действия валидируются regex до `int()`;
  некорректное действие получает ACK «Кнопка недоступна.» без мутации state.
- `TaskMemoryMixin.callback`: проверяет query/message/from/chat/types data
  и id; non-dict/None/non-str data больше не вызывает исключений.
  - `_observe_one`: сохранён контракт `stamp < watermark` + tombstone;
    попытка сделать watermark включительным (`<=`) откатана, поскольку
    отбрасывала новое одновременное сообщение и ломала Linux memory gate
    (`qa/clear_mass_256.py`); TJ-SEC-2026-003 — false positive.
  - `step(now)`: удаляет expired `jm_tombstones` и `jm_feedback`.
- `DeepSearch.callback`, `story_bridge._valid_callback`,
  `story_bridge.handle`: проверяют типы query/message/from/chat/text.
- `control_plane.command`: требует dict update/message и string text.
- `bot_22_experimental.handle`: отклоняет malformed update/callback/
  business_connection/business message; не падает на не-dict полях;
  сохраняет owner/private/connection проверки.
- `broadcast_admin.handle` и `BroadcastManager.handle`: coercion только
  строковых text/data и dict-структур; malformed update возвращает False
  без исключения.

### 1.4. `memory_pragmatics.py`, `voice_intelligence.py`

- `semantic_text`: anchored `_REASSURANCE_TAIL` + ручной trim пробелов/
  разделителей вместо backtracking `(?:\s*[,;-]\s*|\s+)\bне...$`.
- `voice_intelligence.summarize`: `(?<=\S)` lookbehind для разрыва фраз;
  удаление trailing filler через anchored search + trim, без квадратичного
  `[, ]+...$`.
- Семантика reassurance/filler сохранена; adversarial whitespace-вход
  обрабатывается линейно.

### 1.5. `reminders_llm.py`

- `ProviderAdvisor.url` для remote: обязательный `https://`, запрет
  username/password/fragment, localhost/`.localhost`/`.local`, literal
  private/loopback/link-local/multicast/reserved/unspecified IP; local
  UDS провайдер не изменён.
- Внешний LLM по-прежнему отключён по умолчанию; consent/ключ обязательны.

### 1.6. `ops/emergency_notify.py`

- HTTP-клиент создаётся с `follow_redirects=False, trust_env=False`, чтобы
  не использовать ambient HTTP(S)_PROXY при отправке с BOT_TOKEN.

### 1.7. CI/Supply Chain и systemd

- Все `.github/workflows/*.yml`: Actions закреплены на 40-hex SHA
  (`checkout` v4.2.2, `setup-python` v5.6.0, `upload-artifact` v4.6.2,
  `download-artifact` v4.3.0), добавлен `persist-credentials: false` для
  checkout, сохранены `permissions: contents: read`.
- `hosted-252.yml` evidence job ограничен `head.repo.full_name == github.repository`.
- Добавлен `qa/security_gate_2561.py` и workflow
  `.github/workflows/security-gate-2561.yml` (security tests + static gate +
  pip-audit).
- Добавлен `ops/telegram-journal-hardened.conf` (не применялся на
  production) с `NoNewPrivileges`, `PrivateTmp`, `PrivateDevices`,
  `ProtectSystem=strict`, `ProtectHome`, `ProtectKernelTunables/Modules`,
  `ProtectControlGroups`, `ProtectClock/Hostname`, `RestrictSUIDSGID`,
  `LockPersonality`, `RestrictRealtime`, пустым `CapabilityBoundingSet`,
  `RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6`, `UMask=0077`,
  `MemoryMax=768M`, `TasksMax=256`, `LimitNOFILE=65536`, StateDirectory/
  LoadCredential.

## 2. Новые регрессионные тесты

`qa/test_security_regression_2561.py` — 61 тест:

| Группа | Кол-во | Что проверяет |
|---|---:|---|
| InputValidationSecurityTest | 6 | private/callback sender, control command, valid_connection, valid_update matrix, minimize depth/redaction |
| LiveIngressSecurityTest | 6 | malformed batch/cursor, mixed batch, oversized update, counterparty archive_off/revoke, owner archive_off |
| CallbackSecurityTest | 7 | numeric actions, foreign owner/chat/stale revision, malformed query, memory/deep-search/story handlers |
| BroadcastSecurityTest | 4 | admin-only, malformed update, entity sanitization, audience fail-closed |
| ReDoSAndResourceLimitSecurityTest | 3 | linear whitespace handling + filler semantics |
| TaskStateSecurityTest | 4 | same-second replay blocked by tombstone, next-second allow, profile-local watermark, expired cleanup |
| StorageAndFilesSecurityTest | 8 | plaintext-at-rest, tamper fail-closed, key isolation, CSV injection, multipart, media budget, release path, Ed25519 deployment event |
| LLMSecurityTest | 6 | proposal injection schema, payload allowlist, remote URL/public host, LLM cannot promote ignore, injection flags, intelligence contract |
| StoryAndPrivacySecurityTest | 7 | Vault AEAD, consent/token/revoke, notice escaping, forwarded privacy command, voice attestation gates/key preservation/TTL removal |
| SupplyChainAndConfigSecurityTest | 6 | workflow pins/permissions/credentials, no obvious credentials, hardening profile, emergency notifier, installer static guards |
| CombinedScenarioSecurityTest | 4 | cross-profile callback token, revoked archive stale results, prompt injection, private sender spoof |

Дополнительно `qa/security_gate_2561.py` проверяет: workflow pins/read-only/
persist-credentials, отсутствие опасных AST-примитивов (pickle/yaml/eval/
exec/shell=True), secrets patterns, pinned lock-файлы, hardening profile.

## 3. Совместимость и риск регрессии

- Схемы SQLite, ключи, формат `queue`, `jr_inbox`, backup/restore и
  deployment receipts не менялись; миграции не требуются.
- Изменения поведения:
  - malformed Telegram updates/размер >512 KiB отбрасываются с метрикой
    `invalid_update` вместо падения/зацикливания;
  - remote LLM endpoint с localhost/private IP/credentials/fragment
    отклоняется.
  - Watermark очистки задач не изменён (`stamp < watermark` + tombstone):
    новое сообщение в ту же секунду допускается контрактом, а same-second
    replay очищенного источника блокируется tombstone.
- Windows portable regression (1460/1460) и все существующие security/
  voice/story/broadcast тесты PASS; Linux native regression (1494/1494),
  memory gates и lifecycle rehearsal PASS через CI на точном чистом SHA
  ветки.
- Rollback: изменения только в коде/документации/тестах/workflow;
  production-данные и ключи не затронуты. Если security-кандидат будет
  развёрнут позже, откат выполняется штатным rollback-каталогом без
  возврата старых DB snapshot.
