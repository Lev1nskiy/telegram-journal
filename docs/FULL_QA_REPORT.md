# Full QA Report 2.5.7 RC

## Локальный Windows portable прогон

- Команда: `python qa/local_qa_2511.py --output <OUT>` на candidate checkout (Windows; `windows_import_compat` для POSIX-совместимости).
- Результат: **PASS**, scope `PORTABLE_FUNCTIONAL`, tests_run **3123**, pass **3123**, fail **0**, errors **0**, skip **0**, seconds 277.6, commit source `0774083d7dea492fcc6c256dae2855ca7dc066a4` (локальный прогон на 7b384ff до финального fix-коммита с 1 добавленной регрессией; точный SHA и Linux CI-результаты — в evidence.json). Windows даёт только `PORTABLE_FUNCTIONAL`: POSIX ownership/systemd/cgroup/root/реальный Groq им не проверяются.
- В прогон входят все `qa/test*.py` (включая `qa/test_intelligence_257.py`, `qa/test_security_257.py`, `qa/test_security_gate_257.py`, PR27 `qa/test_dialog_archive.py`/`test_native_access.py`, Phase II/Phase I security, voice, search, archive, lifecycle/deployment tests) кроме исторически исключённых на Windows модулей, перечисленных в отчёте (`excluded_modules`); исключённые кейсы явно отмечены `NOT_RUN`/`NOT_VERIFIED` в `excluded_cases`.

## Выделенные проверки

| Проверка | Результат | Артефакт/команда |
|---|---|---|
| Memory 2.0 holdout 1200 + mandatory 32 | PASS: Precision 1.000000, Recall 0.977737, FPR 0.000000, mandatory 32/32 | `qa/memory_quality_257.py`, [MEMORY_QUALITY_REPORT.md](MEMORY_QUALITY_REPORT.md) |
| Search 340 запросов | PASS: Recall@5 1.0000, MRR 0.9708 | [SEARCH_BENCHMARK_REPORT.md](SEARCH_BENCHMARK_REPORT.md) |
| Voice 200 OGG + reference pipeline | PASS: Precision 1.0000, Recall 1.0000, parity 200/200; real ASR NOT_VERIFIED | [VOICE_QA_REPORT.md](VOICE_QA_REPORT.md) |
| Archive/PR27 | PASS: 63 тестов, failed 0 | `qa/archive_reliability_257.py` |
| Security regression | PASS: 1683 прежних + 16 новых security тестов; gate fast PASS локально + CI artifact security-gate-257-fast; release/deep на точном SHA в CI | [SECURITY_REGRESSION_REPORT.md](SECURITY_REGRESSION_REPORT.md) |
| Performance 5..1000 | локально 5..25 PASS: RAM ≤+1.48%, CPU ≤+6.25%, p95 ≤+3.20%; полный 5..1000 и итоговый PASS — Linux CI artifact `rc257-performance`/evidence.json на точном SHA | [PERFORMANCE_REPORT.md](PERFORMANCE_REPORT.md) |
| Soak | PASS: 1821 итераций, RSS growth 6.168 MiB, max queue 11 | [RESOURCE_USAGE_REPORT.md](RESOURCE_USAGE_REPORT.md) |
| Flaky30 | CI job `flaky30` на точном SHA (повтор concurrency/delivery 30 раз); локально входит в regression | `qa/repeat_flaky_phase2.py` |
| Linux regression / lifecycle / memory / performance / security gate | CI workflows `rc257.yml`, `security-gate-257.yml` на точном финальном SHA; run/artifact IDs — в `dist/2.5.7/evidence.json`; локальный Windows не выдаётся за Linux | `tools/release_manifest.py verify`, `qa/run_hosted_release_257.sh` |
| Migration/backup/restore/rollback | PASS в изолированном lifecycle CI (artifact `rc257-lifecycle`); локальные unit/integration тесты PASS | [MIGRATION_REPORT.md](MIGRATION_REPORT.md), [BACKUP_RESTORE_REPORT.md](BACKUP_RESTORE_REPORT.md), [ROLLBACK_REPORT.md](ROLLBACK_REPORT.md) |
| Live QA / реальный Groq / 24h / production root | **NOT_VERIFIED** (требуют владельца и production) | [LIVE_QA_PLAN.md](LIVE_QA_PLAN.md), [OWNER_ACTIONS.md](OWNER_ACTIONS.md) |

## Ограничения

- Windows-прогон — `PORTABLE_FUNCTIONAL`; Linux ownership/systemd/cgroup/age/root/systemctl и реальный внешний ASR не проверяются на Windows.
- Артефакты CI на точном финальном SHA являются доказательством Linux-гейтов; как только коммит опубликован, `evidence.json` комплекта привязывает run/artifact IDs, manifest, source.zip, отчёты и SHA-256. Отчёт не объявляет PASS до фактического завершения CI.
