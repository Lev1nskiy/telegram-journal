# Search Privacy Report — 2.5.7.1 RC

- Запросы и сообщения не отправляются внешним сервисам: E5 ONNX работает локально, runtime не делает сетевых запросов; ops-загрузка весов выполняется только root-оператором из pinned HTTPS с SHA-256 и не входит в runtime обработку запроса.
- Индекс остаётся производным и зашифрованным (Fernet профиля), HMAC-связи owner/cid/chat/message/scope/revision/observation проверяются в `read_source`; при отзыве доступа `access_changed()` удаляет документы/jobs scope.
- `search_relevance_gate.py` — pure in-memory модуль: нет logging/socket/requests/urllib/subprocess/sqlite3/pickle/yaml/os, нет open/print/eval/exec; plaintext-кэш запросов/сообщений отсутствует (единственный bounded `@lru_cache(maxsize=8192)` — отдельные нормализованные основы слов `stem`, без текстов запросов/документов).
- Query profile не логируется и не сохраняется; `provider.status` содержит только bounded counts/state/reason codes, без текста запроса, embeddings и payload; UI показывает только excerpt/источник/время и причину совпадения без внутренних коэффициентов.
- `matches()` и access/scope проверки выполняются до ранжирования и повторно при отдаче snapshot; exact-режим не расширяет доступ; Story Insights не расширялись.
- Security-проверки: 197 сценариев 2.5.7.1 (изоляция владельцев/scope, отзыв доступа, очистка embeddings, malformed/oversized/Unicode/ReDoS/SQLi/path traversal/prompt injection, отсутствие сетевых/logging side effects) — PASS; 1683 прежних сценария сохранены.
- Ограничение: метаданные (размер SQLite/время) и локальные ОС-права не заменяются шифрованием; production root/systemd hardening остаётся NOT_VERIFIED.
