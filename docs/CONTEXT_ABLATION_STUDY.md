# Контекстные абляции

Измерены model context windows 1024 и 2048 на одинаковом development sample и нескольких output contracts. Результаты bool/GBNF совпадали по actionability, при различавшихся syntax/evidence gates; увеличение окна само по себе качество не восстановило.

Текущий production-safe baseline использует ограниченный CrossMessageContext, topic barriers, explicit reply, роли и original timestamps. Тесты проверяют три сообщения одной задачи, пять сообщений переноса/нижней границы, неоднозначность двух задач, смену темы, retention/access и обратный порядок завершения ASR.

Полная семантическая матрица current-only/previous/5/10/20/semantic/reply/hybrid/LLM/specialized и окна 256/512/4096 ещё не измерена. Нельзя подменить её unit-тестами либо двумя token windows. Это отдельный NOT VERIFIED gate полной интеллектуальной активации.

Приватные диалоги не использовались. Model generation не запускается под SQLite transaction/profile lock; синхронный компактный veto работает в существующем bounded account worker.
