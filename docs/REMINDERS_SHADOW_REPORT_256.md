# Shadow Mode и сравнительный отчёт 2.5.6 RC

## 1. Что такое Shadow Mode 2.5.6

`reminders_shadow.py` рядом с гибридным решением запускает детерминированный rules-snapshot и сохраняет только агрегированные счётчики сравнения: `shadow_compared`, `shadow_changed`, `shadow_candidate_*`, `shadow_baseline_*`. Текст сообщений, действия, ID и причины в диагностику не пишутся. Shadow Mode не создаёт/не изменяет задачи, очередь и уведомления (проверяется `CLEAR-030` и `test_reminders_256.py`).

## 2. Историческое сравнение 2.5.5.2 → 2.5.6 на одном корпусе

Baseline измерен в отдельном detached worktree коммита `6bfc861935fdf96cf27e2ce03a4bb41660963674` на `qa/corpus256/`; отчёт: `docs/qa-256/baseline-benchmark-256.json`. Candidate отчёт: `docs/qa-256/benchmark-256.json`.

| Набор / метрика | Baseline 2.5.5.2 | Candidate 2.5.6 | Изменение |
|---|---:|---:|---:|
| Labeled held-out precision (TP/FP/FN/TN: 425/0/0/512) | 0.878465 | 1.0 | +0.121535 |
| Labeled held-out recall | 0.969412 | 1.0 | +0.030588 |
| Deferred explicit recall (125) | 1.0 | 1.0 | 0 |
| Casual false-task rate (412) | 0.138350 | 0.0 | −0.138350 |
| Contrast pairs accuracy (300 пар) | 0.80 | 1.0 | +0.20 |
| Executor accuracy (300) | 0.89 | 1.0 | +0.11 |
| Temporal accuracy (300) | 0.86 | 1.0 | +0.14 |
| Multi-task F1 (200) | 1.0 | 1.0 | 0 |
| 30 screenshot examples FP peer/owner | 20/30, 15/30 | 0/30, 0/30 | устранено |

## 3. Прочие наборы candidate

500 многосообщенческих сценариев, 200 уточнений, 200 голосовых, 100 anti-spam, 50 cleanup и 30 сценариев `CLEAR-001..030` — все PASS; дублей/утечек/восстановленных задач/напоминаний — 0. Для baseline эти наборы не запускались как единый кандидатный конвейер (в старом коде отсутствуют `/tasks_clear`, tombstone/watermark, группировка уведомлений и новые LLM/контекстные проверки), поэтому сравнение ограничено общими статическими метриками и отдельным замером 30 скриншотных примеров.

## 4. Свежий независимый корпус `qa/corpus256_final` (1353 labeled)

Дополнительное сравнение на корпусе, созданном после цикла исправлений (0 нормализованных дублей и 0 пересечений с исходным/discovery):

| Метрика | Baseline 2.5.5.2 | Candidate 2.5.6 |
|---|---:|---:|
| Full labeled precision / recall | 0.850602 / 0.678846 | 1.0 / 1.0 |
| Held-out precision / recall | 0.857143 / 0.672 | 1.0 / 1.0 |
| Deferred recall (300) | 0.836667 | 1.0 |
| Casual FP rate (533) | 0.116323 (62 FP) | 0.0 (0 FP) |
| Executor accuracy | 0.656579 | 1.0 |
| Temporal suite accuracy (100) | 0.79 | 1.0 |
| Multi-task F1 (80 строк) | 0.89375 | 1.0 |

Candidate также проходит clarifications 60/60, scenarios 40/40, voice 60/60 (parity 1.0), anti-spam 40/40 (0 дублей/утечек), cleanup 30/30 (restored 0), leakage 0; `CLEAR-001..030` 30/30 и массовая очистка 9/9. Отчёты: `docs/qa-256/independent-final-256.json`, `baseline-independent-256.json`, `clear-scenarios-256.json`, `clear-mass-256.json`.

## 5. Ограничения

Сравнение выполнено на синтетических данных; реальные пользовательские переписки не использовались. Baseline-замер на Windows — `PORTABLE_FUNCTIONAL`. Оба корпуса синтетические; в исходном `qa/corpus256` аудит выявил 144 группы нормализованных дублей (288 строк) и 1258 near-duplicate пар, в финальном — 133 near-duplicate пары шаблонных вариаций при 0 нормализованных дублей; 100% метрики не заменяют Live QA владельцем. Shadow Mode в runtime является диагностическим и не влияет на пользовательские задачи; включение внешнего LLM в shadow не требуется.
