# Archive Regression Report — 2.5.7.1 RC

- `qa/archive_reliability_257.py`: **63/63 PASS**, failed=0; modules: qa.test_dialog_archive=PASS, qa.test_native_access=PASS, qa.test_ingress_2502=PASS, qa.test_ephemeral_media=PASS, qa.test_reply_media_probe=PASS.
- Сохранены PR №27 инварианты: `dialog_archive.py`, `journal_access.py`, `journal_accounts.py`, consent boundary `since_cid/since_message_id`, `connection_status`, `status_state`, `ja_dialog_skips`, `ja_limit_state`, атомарный cursor/transaction, Phase I/II security.
- Взаимодействие архива и нового поиска проверено новыми сценариями 2.5.7.1: удаление версии очищает `js_documents`/`js_jobs`; редактирование инвалидирует старый вектор; отзыв доступа (`access_changed`) удаляет документы/jobs scope и закрывает semantic/lexical выдачу; corrupted payload удаляется/ставится в bounded repair; retention expiry скрывает источник; контекст/reply проверяется тем же access/scope; удалённые/недоступные данные не возвращаются через старые embeddings.
- Story Insights: существующий разрешённый функционал не расширялся; регрессия сохранена (полная regression).
- Ограничение: реальные Telegram edit/delete/reconnect и production Live QA — NOT_VERIFIED до разрешения владельца.
