# Phase II — отчёт о производительности и ресурсах (2.5.6.2 RC)

Дата: 2026-12-17. Ветка: `opencode/security-hardening-phase2`.
Все измерения синтетические: HTTPX `MockTransport`, локальные зашифрованные
SQLite-профили, без реального Telegram/Groq/LLM и без production VPS.
Результаты не являются гарантией ёмкости VPS или бесплатного тарифа.

## 1. Методика

- `qa/benchmark_security_phase2.py` запускает `exercise(users)` из
  `qa/benchmark_concurrency.py` в отдельных процессах Python для baseline
  `2.5.6.1 RC` (`aaeae82b…`) и candidate `2.5.6.2 RC`.
- Население: `5, 10, 25, 50, 100, 250, 500` + `1000` (`--include-1000`),
  каждый прогон в чистом процессе/временном каталоге.
- Метрики: общее время, throughput, CPU seconds/percent, peak RSS, размер
  inbox/outbox/tasks, количество и суммарный размер SQLite-файлов
  (`database_bytes` добавлен в candidate), p50/p95/p99 задержек, mixed load
  (business_message + edited + deleted), `PRAGMA integrity_check`.
- Целевой порог overhead candidate к baseline: **≤10%** по wall time.
- Workflow: `.github/workflows/phase2-qa-2562.yml`, job `performance`,
  артефакт `phase2-performance-2562` (`performance-2562.json`).

## 2. Фактические результаты промежуточного CI-прогона (SHA 244ab17)

На промежуточном коммите `244ab17f4329` (до финальных документационных
изменений) job `performance` выполнил пользователей 5–1000:

| users | baseline | candidate | wall overhead |
|---:|---|---|---:|
| 5 | PASS (1.93 c) | PASS (1.82 c) | -5.66% |
| 10 | PASS (2.59 c) | PASS (2.63 c) | +1.47% |
| 25 | PASS (4.76 c) | PASS (4.88 c) | +2.53% |
| 50 | PASS (9.80 c) | PASS (9.60 c) | -2.00% |
| 100 | PASS (19.58 c) | PASS (19.69 c) | +0.57% |
| 250 | FAIL (harness timeout) | FAIL (harness timeout) | — |
| 500 | FAIL (harness timeout) | FAIL (harness timeout) | — |
| 1000 | FAIL (harness timeout) | FAIL (harness timeout) | — |

Для 5–100: max wall overhead **2.53%**, median **0.57%** (в пределах цели
10%), RSS candidate на 100 users ~101.3 MiB, `database_bytes` ~33.8 MiB,
`integrity_ok=true`, `database_count=users+2` (центральная БД + профили).

**Причина FAIL на 250+:** не деградация продукта, а жёсткий лимит 20 секунд
в тестовом harness `qa/benchmark_concurrency.py` (`Mixed load timeout` и
`Controlled benchmark timeout`). На промежуточном SHA `244ab17` оба поколения
падали одинаково. Лимиты масштабированы по числу пользователей
(`max(20, 20+users*0.5)` для основного batch и `max(20, users*0.5)` для mixed
load).

На следующем промежуточном SHA `6bcef7a` candidate успешно прошёл 250
пользователей (52.7 c), 500 (110.4 c) и 1000 (239.7 c), однако baseline
`aaeae82` всё ещё падал: в его собственном (baseline) checkout
`qa/benchmark_concurrency.py` оставались старые 20-секундные константы.
`qa/benchmark_security_phase2.py` теперь перед запуском baseline применяет
`patch_legacy_harness()` — масштабирует **только** две константы таймаута в
изолированном baseline-checkout (продуктовый код baseline не меняется;
candidate использует те же масштабированные лимиты; в отчёте выставляется
`harness_timeout_scaled`). Финальный прогон 5–1000 выполняется на точном SHA
релиза; результат, метрики и статус PASS/FAIL фиксируются в `evidence.json`
(`checks.performance`) и артефакте `phase2-performance-2562`. Без PASS этого
job релизный комплект не собирается (`build_security_kit_2562.py`).

## 3. Ограничения измерения

- Синтетика на общем CI-железе (Ubuntu 24.04, Python 3.12): шум CPU/IO
  влияет на единицы процентов; для больших populations один прогон.
- Не измерялись: реальный Telegram rate limit/сеть, Groq ASR, внешний LLM,
  поиск/ONNX-латентность (нужны модельные ассеты — `NOT_VERIFIED`),
  длительный multi-day soak, production VPS под реальной нагрузкой.
- `database_bytes` отсутствует у baseline 2.5.6.1 (поле добавлено в Phase II),
  поэтому сравнение размера БД — только информационное для candidate.
- Миграция/backup/restore/rollback/crash recovery измеряются отдельно в
  изолированной Linux-репетиции (`rc2562.yml`, артефакт lifecycle), а не этим
  benchmark.
- В baseline checkout масштабируются только константы таймаута harness
  (не продуктовые модули); это документировано в `limitations` отчёта и поле
  `harness_timeout_scaled`.

## 4. Вывод

Для 5–100 пользователей подтверждён overhead в пределах цели ≤10%
(max 2.53%, median 0.57% на SHA `244ab17`; на `6bcef7a` max 0.06%, median
-1.45%); рост памяти и БД линейный и ограничен. Candidate подтвердил
работоспособность на 250/500/1000 пользователях; baseline сравнивается с теми
же масштабированными лимитами harness. Окончательный статус `performance` —
только по `evidence.json`/артефакту на точном финальном SHA, без переноса
результатов с промежуточных коммитов.
