# Soak Report — 2.5.7.1 RC

Инструмент: `qa/soak_2571.py` — изолированный синтетический профиль, повторные Memory decisions и отправка business-сообщений, без сети/Telegram/Groq/LLM; измеряются RSS, temp/SQLite WAL, queue high-water, tasks, p95 drift.

- duration actual: 120.188 c (requested 120 c); iterations 1801; result **PASS**;
- RSS start/end/growth: 77.406 / 83.902 / **6.496 MiB**;
- max_queue 11, max_tasks 170, temp_growth 0 bytes;
- p95 first/last/drift: 1.6494 / 1.5917 ms / -3.5 %; errors [].

Ограничения: Выполнен 120-секундный синтетический soak (как в CI 2.5.7); рекомендованные 2 часа и тем более production 24 часа не выдаются за выполненные — статус `NOT_VERIFIED` для 2h/24h, 24h наблюдение выполняется владельцем после установки. Production-наблюдение описано в OBSERVATION_PLAN.md и Live QA остаётся за владельцем.
