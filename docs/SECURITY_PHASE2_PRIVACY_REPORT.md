# Phase II — технический аудит приватности и жизненного цикла данных (2.5.6.2 RC)

Дата: 2026-12-17. Ветка: `opencode/security-hardening-phase2`.
Документ — технический аудит, **не юридическое заключение**. Production не
изменялся; тесты только синтетические, без реальных переписок и ключей.

## 1. Новые результаты Phase II

- **Protected/ephemeral direct control**: `minimize(update)` теперь выполняется
  до определения owner/lane/control. Текст защищённого/ephemeral сообщения не
  попадает в контрольную строку и не сохраняется; `ControlPlane.enqueue`
  безопасно отклоняет malformed row как `REJECTED`/`CONTROL_AUTH_FAILED`.
  Это закрывает High-дефект `TJ-SEC-2026-016`, который одновременно был
  DoS и потенциальным отклонением от минимизации.
- **Remote LLM**: до реального соединения проверяются все A/AAAA записи
  hostname (только globally routable), соединение пинится на проверенный IP;
  ответ читается потоково с лимитом `max_response_bytes`; UDS-путь
  нормализуется и ограничен каталогом `/run/telegram-journal-llm/`.
  Allow-listed payload без ID/секретов, внешний LLM по-прежнему выключен по
  умолчанию и требует consent+key. Закрыт `TJ-SEC-2026-018`.
- **Story/Vault**: сохраняются AES-GCM AAD owner/bot, HMAC-контекст, отдельный
  Vault вне application backup, согласия с версиями/хэшами, QR-only вход,
  отзыв/`log_out`, отсутствие LLM/backup-утечек и недоступная карточка только
  как числовой факт. Phase II: 146 сценариев, PASS.
- **Секреты и логи**: `AsyncTelegram` больше не пробрасывает произвольные
  исключения транспорта с URL/токеном; sync Telegram читает ответ с лимитом
  4 MiB; `emergency_notify` обрабатывает non-dict JSON как `UNKNOWN_DELIVERY`;
  секреты не логируются и не коммитятся. Phase II: 92 сценария, PASS.
- **Task Manager/clear**: очистка владельцем затрагивает все активные задачи
  его профиля (включая временно отключённые/cid-mismatch диалоги) в
  `BEGIN IMMEDIATE`; чужие профили не затрагиваются; watermark/tombstone
  контракт сохранён (`TJ-SEC-2026-021`, `003` false positive).
- **Broadcast**: admin видит и меняет только свои кампании (системные
  `owner=0` — по назначению); пересечение прав администраторов закрыто.
- **Voice**: policy v2 scope fail-closed при пустом/невалидном env scope;
  календарный TTL не возвращён; Groq получает только аудио-байты при
  действующей attestation; half-open breaker освобождается при non-provider
  исходах; персональные данные/ключ не попадают в логи и уведомления.

## 2. Согласованность с пользовательскими обещаниями

- `/privacy`, `/consent`, `/archive_privacy`, `/voice_status`, Story-документы
  и пользовательское объявление `SECURITY_PHASE2_USER_ANNOUNCEMENT.md` не
  содержат внутренних SHA/классов/тестов и соответствуют фактическим потокам.
- Внешний LLM отключён по умолчанию; Voice работает только при подтверждении
  Free/ZDR владельцем; Story не передаёт сессии в LLM и не собирает пароль/2FA.
- Protected/ephemeral/paid-контент минимизируется и не скачивается обычным
  архивом; скрытые зрители Story не деанонимизируются.
- Удаление в Telegram не удаляет уже сохранённую архивную копию; это
  задокументировано. `/archive_delete` удаляет профильные записи/кэш/очереди,
  но не отзывает доставленное и старые age-backups.
- Age-backup не включает Story Vault; backup шифруется age и проверяется
  штатным верификатором.

## 3. Privacy-гейты и тесты

| Область | Сценариев Phase II | Результат |
|---|---:|---|
| Telegram ingress/redaction/owner | 178 | PASS |
| Authorization/isolation профилей | 216 | PASS |
| SQLite/крипто/ключи | 138 | PASS |
| Task memory/clear/tombstones | 156 | PASS |
| Files/media/export/CSV | 78 | PASS |
| Voice/Groq privacy | 130 | PASS |
| LLM/SSRF/prompt injection | 134 | PASS |
| Story/Vault/consent | 146 | PASS |
| Secrets/logs/notifier | 92 | PASS |
| Supply chain/CI | 89 | PASS |
| Concurrency/fault | 105 | PASS |
| Resource limits | 63 | PASS |
| Backup/migration/rollback | 73 | PASS |
| Phase II regressions | 24 | PASS |
| **Итого Phase II** | **1622** | **PASS (локально; Linux CI на точном SHA — artifact)** |

Phase I дополнительно содержит 61 security-сценарий (всего 1683).

## 4. Остаточные вопросы (требуют владельца/юриста)

- Юридическая оценка трансграничной передачи голосового аудио в Groq,
  правовых оснований, сроков хранения age-backups и публичного запуска Story
  Insights (152-ФЗ и применимое законодательство) — `NOT_VERIFIED`.
- Политика retention резервных копий и порядок их безопасного удаления —
  решение владельца.
- Root/оператор VPS технически может читать ключи и данные процессов; это
  ограничение модели угроз, а не дефект кода.
- Реальные Telegram/Groq Live QA и проверка фактических прав/согласий на
  production не выполнялись — `NOT_VERIFIED`.
- Глобальная квота числа профилей не вводилась (меняет продуктовую модель);
  существующие лимиты inbox/media/queues/tasks и MediaBudget снижают риск.
