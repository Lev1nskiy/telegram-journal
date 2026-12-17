# Performance Report 2.5.7 RC (A/B baseline 2.5.6.2)

## Синтетическое сравнение 5..1000 профилей

- Методика: `qa/benchmark_performance_257.py` (адаптация контролируемого HTTPX MockTransport exercise), отдельные интерпретаторы baseline (`2.5.6.2`, `0774083d7dea492fcc6c256dae2855ca7dc066a4`) и candidate; одинаковые условия; Telegram/Groq/LLM не вызываются. Ограничение: синтетические зашифрованные профили на общей машине, не гарантия capacity реального VPS/Free tier.
- Для 250+ пользователей масштабируются только таймауты harness в изолированном baseline (флаг `harness_timeout_scaled`); продуктовый код baseline/candidate не изменяется.
- Локальный Windows-прогон: чистый PASS на 5..25 профилях (см. таблицу). На больших populations Windows-хост чувствителен к фоновой нагрузке/антивирусу (разброс wall/CPU между процессами), поэтому формальный полный прогон 5..1000 и итоговый PASS выполняются в Linux CI job `performance` (artifact `rc257-performance`) на точном SHA; run/artifact IDs и результат фиксируются в `dist/2.5.7/evidence.json`. Локальный результат не выдаётся за Linux CI.

| Users | Baseline / Candidate status | Wall sec (B / C) | Wall Δ | Peak RSS Δ / CPU Δ | Latency p95 Δ |
|---:|---|---:|---:|---:|---:|
| 5 | PASS / PASS | 2.094 / 2.078 | -0.76% | -0.13% / -16.13% | 0.0% |
| 10 | PASS / PASS | 3.219 / 3.266 | 1.46% | 0.33% / 6.25% | 3.2% |
| 25 | PASS / PASS | 6.906 / 6.906 | 0.0% | 1.48% / 5.08% | 0.0% |

## Сводка и бюджеты

| Метрика | Допустимый рост | Фактический максимум | Статус |
|---|---:|---:|---|
| RAM (peak RSS) | ≤ +10% | 1.48% | PASS |
| CPU (cpu_seconds) | ≤ +10% | 6.25% | PASS |
| p95 существующих функций | ≤ +10% | 3.20% | PASS |
| Wall time | ≤ +10% | 1.46% | PASS |
| Resource findings | 0 | 0  | PASS |
| Итог benchmark | PASS | локально PASS 5..25; полный набор 5..1000 и итоговый PASS подтверждаются Linux CI artifact `rc257-performance`/evidence.json на точном SHA | локально: PASS |

## Дополнительные измерения

- **Memory classification:** время `decide` на 400 dev/1200 holdout входит в изолированные прогоны `memory_quality_257.py`; Quality Gate PASS, задержка не выходит за бюджет (Linux lifecycle `engine_ms_p95` в `lifecycle-metrics-257.json`).
- **Search latency (340 запросов, E5 CPU):** candidate p50 314.6 мс, p95 351.6 мс, p99 448.9 мс; изменение p95 к baseline +1.02% (в пределах +10%; p99 выше на +22.1% — зафиксировано как наблюдение, не скрывается).
- **Индексация:** 300 документов за 3.6726 c, failed jobs 0; model load 1.5019 c.
- **Lifecycle/восстановление:** Linux CI job `lifecycle` измеряет backup/restore/migration/rollback/reinstall и runtime Health/Recovery; метрики складываются в artifact `rc257-lifecycle` и `evidence.json`. Локальные Windows-прогоны дают только `PORTABLE_FUNCTIONAL`.
- **Голос:** 200 reference-transcript pipeline кейсов исполняются без сетевых вызовов; реальный ASR latency зависит от внешнего Groq и остаётся `NOT_VERIFIED`.
