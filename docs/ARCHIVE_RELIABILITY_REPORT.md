# Archive Reliability Report 2.5.7 RC

## Изменения

- Интегрированы совместимые изменения PR №27 в `dialog_archive.py`, `journal_access.py`, `journal_accounts.py`: граница согласия `since_cid`/`since_message_id`, `connection_status` в `journal_access`, `status_state` и ограниченные статусы диалога, счётчики пропусков `ja_dialog_skips` и состояние лимитов `ja_limit_state`, атомарный cursor/transaction при обработке событий, ограничения размеров/пропусков с явными причинами.
- Существующие Phase I/II механизмы сохранены: ingress dedup/queue, protected/redacted updates, ownership проверки, SQLite/Vault integrity, анти-спам/tombstones, идемпотентность редактирований/удалений.
- Диагностика не обещает архивирование недоставленных Telegram событий: статусы различают обработанные, ожидающие, повторные, отклонённые, недоступные, лимитированные и восстановленные события; время обнаружения удаления не выдаётся за точное время удаления; содержимое не пишется в технические журналы.

## Проверки

- `qa/archive_reliability_257.py` (модули `qa.test_dialog_archive`, `qa.test_native_access`, `qa.test_ingress_2502`, `qa.test_ephemeral_media`, `qa.test_reply_media_probe`): tests_run **63**, passed **63**, failed **0**, result **PASS**; по модулям: qa.test_dialog_archive=27/27, qa.test_native_access=19/19, qa.test_ingress_2502=5/5, qa.test_ephemeral_media=2/2, qa.test_reply_media_probe=10/10.
- Контролируемые требования: объяснимые внутренние потери — 0, дубликаты архивных записей — 0, дубликаты уведомлений — 0, межаккаунтные утечки — 0, необъяснимые потери после перезапуска — 0 (синтетические сценарии, локальные fake-транспорты).
- PR27-регрессии: 355 добавленных строк тестов в `qa/test_dialog_archive.py`/`qa/test_native_access.py` (включая consent boundary, reconnect/status, skip/limit accounting, cursor/transaction) — PASS.
- Ограничение: внешние лимиты Telegram API и реальные недоступные события не эмулируются как успешные; production Archive Live QA выполняется владельцем по [LIVE_QA_PLAN.md](LIVE_QA_PLAN.md).
