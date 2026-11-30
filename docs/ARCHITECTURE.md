# Архитектура 2.4.3 RC

Один HTTP Bot API polling → durable encrypted inbox + cursor commit → Business Connection / Owner Resolver → NativeAccess → account worker → DialogArchive / Memory → scoped encrypted queue → async Telegram delivery.

Runtime 2.4.2 сохранён: asyncio, pooled HTTPX, ограниченные executor pools, SQLite WAL/busy_timeout, соединение принадлежит создающему потоку. Сеть не удерживает SQLite-транзакции и owner lock. FIFO по connection lane и account lock, независимые отправка/медиа/экспорт, backpressure, retries 429/5xx, восстановление и health.

`journal_access.py` — новая граница connection facts, обнаружения и хранения. `jn_dialogs` содержит только зашифрованные контексты, индексированные HMAC scope. Новым диалогам назначается стандартная политика без ручного предложения; старые active/pending/blocked, сроки и ключи не переписываются.

`journal_accounts.py` обеспечивает совместимость синхронных тестов и прежнего цикла; рабочая точка входа использует `journal_runtime.py`. Обе модели применяют NativeAccess и владельца подключения. `dialog_archive.py` сохраняет прежние схемы сообщений/версий/очередей, обрабатывает неизвестные оригиналы честно. `archive_search.py` выдаёт только данные текущего владельца с активной политикой и connection; старые cid того же профиля остаются доступны после проверенного reconnect.

`journal_memory.py` сохраняет распознавание и настройки, новый native archive включает прежние правила автоматически. Фактический /memory_off фиксирует optout, который не теряется при следующих событиях. Старые архивы не получают новый Memory-флаг автоматически. Диагностика/Probe сохраняют прежние рамки. Mini App и дополнительные функции не создаются.

[Модель доступа и ограничения HTTP API](TELEGRAM_NATIVE_ACCESS.md). [Аудит](AUDIT_2_4_3.md). [Проверки](QA_2_4_3.md).
