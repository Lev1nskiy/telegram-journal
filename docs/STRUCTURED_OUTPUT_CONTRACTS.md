# Структурированный ответ

intelligence_contracts.schema: ровно schema_version, intent, decision, assignee_role, action, temporal_expression, source_refs, task_ref, requires_confirmation. Дополнительные поля запрещены. Enum ограничены, schema_version точно int1 (bool не подходит), requires_confirmation=true. Разрешены только переданные m/t refs, без дублей. Action≤512 и temporal_expression≤160 — точные фрагменты одного из указанных источников либо null.

SUGGEST требует источников и подтверждения. ADVICE/QUESTION/JOKE/SARCASM/INSULT/HYPOTHETICAL/GENERAL_STATEMENT/NO_ACTION/AMBIGUOUS не могут одновременно быть SUGGEST. Уточнение, перенос, отмена и выполнение требуют task_ref. Недостаточно данных → ABSTAIN. Модель не нормализует «после двух» в выдуманное точное время; календарные решения принадлежат существующему temporal/task pipeline.

Ответ HTTP ограничен64KiB, content8KiB, вход12KiB, generation192токена. Неизвестный ключ, чужая ссылка, несуществующая цитата, JSON error и просрочка → fallback. Системный prompt не считается границей безопасности. Невалидный вывод не записывается как задача.
