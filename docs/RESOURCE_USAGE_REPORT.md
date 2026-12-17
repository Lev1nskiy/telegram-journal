# Resource Usage Report 2.5.7 RC

## Ограничения среды

Измерения выполнены на локальной Windows-машине (portable synthetic harness) и дополняются Linux CI job `performance`/`lifecycle` на точном SHA. Синтетические зашифрованные SQLite-профили не являются доказательством обслуживания 1000 реальных активных пользователей на текущем VPS (2 vCPU / ~3.8 GiB RAM); это инженерное сравнение baseline/candidate.

## Результаты 5..1000 профилей (candidate vs baseline)

- Локально чисто завершены PASS: [5, 10, 25]; провалов/ошибок на этих уровнях нет. Полный набор 5..1000 выполняется в Linux CI (artifact `rc257-performance`), где baseline/candidate проходят все populations; статус/artifact ID — в `dist/2.5.7/evidence.json` на точном SHA. Локальные измерения Windows на больших populations (50+) не используются как доказательство из-за шума фоновой среды.
- Максимальный рост peak RSS (локально 5..25): **1.48%** (лимит +10%).
- Максимальный рост CPU (`cpu_seconds`): **6.25%** (лимит +10%).
- Максимальный рост p95 latency: **3.20%** (лимит +10%).
- Максимальный рост wall time: **1.46%**; `resource_findings`: [].
- Детальная таблица по пользователям — в [PERFORMANCE_REPORT.md](PERFORMANCE_REPORT.md). Локальный Windows harness не является Linux CI-доказательством; полный прогон 5..1000 и итоговый PASS фиксируются в CI artifact/evidence.

## Soak (изолированный синтетический профиль, 120.171 c, 1821 итераций)

| Показатель | Значение | Порог | Статус |
|---|---:|---:|---|
| Iterations / decisions | 1821 / 1821 | — | — |
| Errors | 0 | 0 | PASS |
| RSS start → end | 77.199 → 83.367 MiB (рост 6.168 MiB) | max(64 MiB, 25%) | PASS |
| SQLite файлы start → end | 3345256 → 1789952 bytes | без утечки/неконтролируемого роста | PASS |
| Temp growth | 0 bytes | ≤5 MiB | PASS |
| Max queue high-water | 11 | ≤5000, затем очищается | PASS |
| Max tasks | 171 | контролируемо | — |
| Latency p50 / p95 | 0.9295 / 1.3234 мс | без деградации | PASS |
| p95 first→last window drift | -20.83% | ≤50% | PASS |
| Итог soak | PASS | PASS | PASS |

- Soak проверяет постепенный рост памяти, временные файлы, SQLite/WAL (checkpoint/truncate), очередь, задачи, деградацию задержки и отсутствие зависаний на синтетическом цикле. Реальное 24-часовое production-наблюдение **не выполнялось** и остаётся `NOT_VERIFIED`; механизм наблюдения подготовлен `ops/observe_257.sh` (read-only, 86400 c, отметка `OBSERVATION_COMPLETE` только по фактическому времени).
- Тесты circuit breaker/voice HALF_OPEN/очередей/восстановления покрыты существующими 629 Voice Recovery тестами и полным regression; soak не подменяет реальный Groq ASR.
