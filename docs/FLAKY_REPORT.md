# Flaky Report — 2.5.7.1 RC

- `qa/flaky_2571.py --iterations 50`: **50/50 PASS** (детерминированные gate/date/polarity/parser/scope flow; 0.156 c).
- `qa/repeat_flaky_phase2.py --iterations 50`: запускается в CI job `flaky50` (concurrency/retry/restart/revocation/delivery critical scenarios; artifact `rc2571-flaky50` содержит `flaky50-2571.json`). Порог: 50/50 PASS; периодические падения исследуются, не скрываются повторным запуском.
- Критические новые сценарии: поиск при обновлении/удалении архива, отзыв доступа во время поиска, повторная обработка событий, перезапуск/миграция/восстановление — покрыты security 2.5.7.1 и Linux lifecycle; результаты CI привязаны к точному SHA в evidence.
- Ограничение: synthetic concurrency/retry не заменяет production 24h soak/Live QA.
