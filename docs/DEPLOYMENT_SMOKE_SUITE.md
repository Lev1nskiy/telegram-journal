# Smoke перед установкой

`qa/deployment_smoke_catalog.json` фиксирует 36 test IDs. `ops/deployment_smoke.py` проверяет размер каталога 30–50, отсутствие дублей/skip и фактический count; `deployment_checks.py` показывает завершённые N/M. Завершённый тест ещё не означает итоговый PASS.

Проверяются реальные временные SQLite/Fernet профили: понимание речи/контекст, независимые permissions/refs/contracts, lifecycle поиска, утренняя сводка и Voice. Для всех внешних Telegram/Groq вызовов используются mocks. Real E5 checksum/load/encode canary выполняет установщик отдельно.

Локально 36/36 завершились примерно за 2 секунды. Это переносимая Windows проверка, не proof Linux/systemd. Фактическая Linux длительность берётся из fast stand report и protected tests phase. Полный CI набор не заменён каталогом; все новые tests остаются в discover.

Backup/restore/rollback, root permissions, реальный systemd/recovery не имитируются unittest каталогом: они отдельно проверяются полным и fast installation stands. Никаких live пользовательских отправок smoke не делает.
