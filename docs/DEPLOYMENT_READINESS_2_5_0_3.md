# Допуск 2.5.0.3

Фактический статус CI определяется отчётами GitHub Actions для итогового SHA. Production: NOT VERIFIED; агент его не изменяет.

До PASS всех P0 и итогового SHA устанавливать candidate нельзя. Draft PR не является разрешением merge/deploy. Репозиторий должен оставаться private.

READY: очередь обработана, Health HEALTHY, свежие probes, стабильная служба, целые базы. AVAILABLE_DEGRADED: изоляция доказана, служба работоспособна, но остаются fenced эффекты/внешние ошибки. Это не полное восстановление; receipt и автоматическое объявление не создаются. UNHEALTHY или устаревшие probes: gate FAIL.

Production после установки 2.5.0.2 остановлен по историческому отчёту владельца. Агент его не перезапускал и не менял. Реальное восстановление, доставка служебных ответов и результаты postchecks требуют ручного подтверждения владельца.

Известные пределы: нельзя автоматически доказать исход неизвестной legacy административной отправки без ledger; такие события остаются fenced. Заполненный inbox сохраняет backpressure и честный cursor. Локальный probe не является live Telegram send. Эти пределы не скрываются зелёным CI.

Результаты: [P0, шесть systemd сценариев и архивная нагрузка](https://github.com/Lev1nskiy/telegram-journal/actions/workflows/qa-2503.yml?query=branch%3Arelease%2Fservercheap-2.5.0.3), [SIGKILL/SIGTERM и 1–50 профилей](https://github.com/Lev1nskiy/telegram-journal/actions/workflows/fault-soak-2503.yml?query=branch%3Arelease%2Fservercheap-2.5.0.3), [Search/Voice и 30 минут soak](https://github.com/Lev1nskiy/telegram-journal/actions/workflows/soak-2503.yml?query=branch%3Arelease%2Fservercheap-2.5.0.3). Нужны PASS и совпадение head_sha итогового коммита во всех трёх workflow; прежние запуски не заменяют эту проверку. JSON находятся в артефактах соответствующего запуска.
