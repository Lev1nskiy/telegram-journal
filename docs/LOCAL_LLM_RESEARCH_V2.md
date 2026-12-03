# Local LLM Research V2

В независимых GitHub-hosted Ubuntu stands сравнены Qwen3 0.6B Q8, Qwen3.5 0.8B Q4 и Qwen3.5 2B Q4. Каждый процесс ограничен одним CPU, MemoryHigh 1280M, MemoryMax 1792M, swap 0. Это отдельные stands, не три модели одновременно на VPS.

Qwen3.5 0.8B compact frame: schema/evidence 1.0, development action F1 0.222, p95 около 11.5 с. Qwen3.5 2B compact frame: schema/evidence 1.0, F1 0, p95 около 25.4 с. Они не прошли качество. Длинный первоначальный запуск 2B прерван timeout, checkpoint сохранён; незавершённый эксперимент не считается PASS.

Дополнительно обучена специализированная маленькая head поверх закреплённого E5, без private data и без изменения encoder. На synthetic test precision 0.734/recall 0.870 — кандидат не выбран. Это проверка альтернативы генерации, не production-модель.

`intelligence_models.json.selected=null`, BASELINE по умолчанию. Gemma с gated terms не скачивалась и условия автоматически не принимались. Статусы прежних исследований не заменяют измерений текущего профиля.
