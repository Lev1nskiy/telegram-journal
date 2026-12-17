# Memory Feedback Report — «Это не задача» (2.5.7 RC)

## Реализация

- Кнопка `reject_task` (`memory_tasks.py`) удаляет/исключает задачу из активных представлений, отменяет связанные доставки/напоминания и не восстанавливает её после перезапуска; устаревшие callback-кнопки проверяют активность задачи.
- В зашифрованном `jm_feedback` сохраняется только: `task` (id), `action` (misclassified), `reason_code`, `created_at`, `owner`, `chat`, `cid`, `body_key` — 32-hex SHA-256-подобная сигнатура нормализованных токенов action body. Исходный текст, тело задачи и транскрипт не сохраняются (проверено `qa/test_intelligence_257.py::test_feedback_this_is_not_a_task_blocks_similar_and_is_private` и `qa/test_security_257.py::test_feedback_row_is_encrypted_metadata_without_plaintext`).
- `feedback_blocked(owner, chat, cid, text, stamp, zone)` блокирует только повторную автоматическую задачу с тем же точным action-body signature в пределах того же owner/chat/cid; другой пользователь, другой чат, другое подключение или другая формулировка не затрагиваются (проверки `test_feedback_scope_is_owner_chat_and_connection_isolated`, `test_feedback_block_survives_profile_reopen_and_redelivery`). Глобального обучения и расширяемых списков исключений нет.
- При блокировке инкрементируется только диагностический счётчик `feedback_blocked_similar`; `decide`/жизненный цикл задач не меняются для других сообщений.

## Сравнение качества до/после feedback

| Сценарий | До feedback | После нажатия «Это не задача» |
|---|---|---|
| Повтор исходного «Купи хлеб» в том же chat/cid | создаётся задача | 0 задач, `FEEDBACK_FALSE_POSITIVE`, счётчик `feedback_blocked_similar` |
| Другая формулировка «Купи молоко» | создаётся задача | создаётся задача (без ущерба Recall) |
| Другой профиль / другой чат / другой cid (проверка `feedback_blocked`) | — | возвращает None; guard не срабатывает вне своего scope (существующий owner-уровневый tombstone exact action_key сохраняется как прежде) |
| Перезапуск профиля и повторная доставка | задача могла бы восстановиться tombstone-путём | 0 задач, запись feedback сохраняется в шифрованном виде |
| Holdout 1200 (без ручных feedback-нажатий) | — | Precision 1.000000, Recall 0.977737, FPR 0.000000 |

## Legacy-задачи

`cleanup_candidates(owner, now)` выявляет потенциально ошибочные legacy-задачи (например, body «Дай бог») и возвращает кандидатов для контролируемой обработки (`apply_cleanup(..., accept=True/False)`), но **не удаляет** их автоматически; пользовательские решения сохраняются. Проверка: `test_cleanup_candidate_detects_legacy_dai_bog_without_auto_delete`.
