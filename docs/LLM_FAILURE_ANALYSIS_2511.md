# Почему прежнее сравнение LLM было недостаточным

Старый F1=0.147 на 280 примерах получен после девятиполевого извлечения и строгой проверки цитат, роли, даты и ссылок. Baseline решал более узкую задачу actionability. Показатель «valid» включал application evidence, а не только JSON syntax. Из такого сравнения нельзя выводить универсальную неспособность модели понимать русский язык.

В новом benchmark отдельно записываются JSON parse, schema/types/enums, evidence validity, raw intent и validated-action metrics, finish_reason, token usage, context, SHA модели/backend/prompt/corpus и время. Legacy span validation не ослаблена.

Проверены thinking budget=0, enable_thinking=false, компактный bool, JSON schema, GBNF, совместимый 4-field intent/role/ref/task frame, max_tokens 24/96/192 и контексты 1024/2048. Синтаксическая валидность достигала 100%, но смысл и роль оставались хуже baseline. Малый development sample не является доказательством frozen quality.

Необходимо учитывать дефекты synthetic gold: обнаружены неграмматичные конструкции «чтобы ты» + императив. Исторические labels не переписаны. NO_GO отдельных измерений не означает доказанный предел всей архитектуры; активацию он всё равно запрещает.
