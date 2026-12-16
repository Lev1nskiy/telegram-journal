# Reminders Benchmark 2.5.6 RC

## 1. Синтетический корпус

Генератор: `qa/build_reminders_benchmark_256.py`; файлы: `qa/corpus256/`; только вымышленные/обезличенные данные. Manifest фиксирует SHA-256 каждого файла и разбиение на `development`, `calibration`, `validation`, `held-out`; группы шаблонов не пересекаются между split'ами. Повторная генерация детерминированна.

| Файл | Примеров | Требование | Назначение |
|---|---:|---:|---|
| `labeled.jsonl` | 4016 | ≥ 3000 | Размеченные одиночные сообщения (задачи, бытовые негативы, приветствия, вопросы, цитаты, третьи лица, joint, defer) |
| `scenarios.jsonl` | 500 | ≥ 500 | Многосообщенческие сценарии с реальным профилем |
| `voice.jsonl` | 200 | ≥ 200 | Голосовые транскрипты через реальный durable voice job |
| `contrast.jsonl` | 300 | ≥ 300 | 300 контрастных пар (600 текстов) |
| `executor.jsonl` | 300 | ≥ 300 | 5 классов исполнителей по 60 примеров |
| `temporal.jsonl` | 300 | ≥ 300 | 50 временных шаблонов × 6 контекстных префиксов |
| `multitask.jsonl` | 200 | ≥ 200 | 2–4 действия, разделители, общий/локальный срок |
| `clarifications.jsonl` | 200 | ≥ 200 | Уточнения/переносы/отмена/завершение/назначение исполнителя |
| `antispam.jsonl` | 100 | ≥ 100 | Повторы, перезапуск, защищённые сообщения, тихие кандидаты, просрочка, группировка |
| `cleanup.jsonl` | 50 | ≥ 50 | Помощник очистки, tombstone, отмена доставки, диагностика |

Всего в десяти файлах 6166 строк; `labeled.jsonl` содержит ровно **4016** строк и совпадает с manifest, фактическим подсчётом, генератором и документацией; отчёт сверки — `docs/qa-256/corpus-audit-256.json`.

Отдельно: 30 обязательных сценариев `CLEAR-001..030` (`qa/clear_scenarios_256.py`), массовая очистка 0/1/10/100/1000 задач (`qa/clear_mass_256.py`) и Shadow Mode (`reminders_shadow.py`).

## 2. Команды воспроизведения

```bash
python qa/build_reminders_benchmark_256.py
python qa/benchmark_reminders_256.py --output reports/benchmark-256.json
python qa/clear_scenarios_256.py --output reports/clear-scenarios-256.json
python qa/clear_mass_256.py --output reports/clear-mass-256.json
python qa/digest_quality_256.py --output reports/digest-quality-256.json
python qa/voice_quality_256.py --output reports/voice-quality-256.json
python qa/ux_audit_256.py --output reports/ux-audit-256.json
python qa/evaluate_reminders_llm_256.py --output reports/llm-256.json
JOURNAL_INDEPENDENT_CORPUS="$PWD/qa/corpus256_final" \
  python qa/evaluate_reminders_independent_256.py --output reports/independent-final-256.json
python qa/evaluate_reminders_independent_baseline_256.py \
  --source /path/to/baseline-77b4933 --corpus qa/corpus256_final \
  --output reports/baseline-independent-256.json
python qa/audit_corpus_256.py --output reports/corpus-audit-256.json
```

## 3. Фактические результаты Reminders Engine 2.0 (исходный корпус)

Полный отчёт: `docs/qa-256/benchmark-256.json` (Windows portable functional; не Linux performance proof). Все пороги пройдены; длительность полного прогона в финальном локальном запуске — 24.594 c.

| Suite | Выборка | TP/FP/FN/TN или результат | Метрика | Порог |
|---|---:|---|---:|---:|
| Labeled (held-out) | 937 | TP 425 / FP 0 / FN 0 / TN 512 | Precision 1.0, Recall 1.0, F1 1.0 | ≥0.98 |
| Recall явных отложенных | 125 | 125/125 | 1.0 | ≥0.90 |
| Ложные задачи на бытовом общении | 412 | 0 FP | 0.0 | ≤0.01 |
| Decision accuracy (labeled) | 937 | 937/937 | 1.0 | — |
| Contrast pairs | 300 пар / 600 текстов | TP 300 / FP 0 / FN 0 / TN 300 | Accuracy 1.0 | ≥0.98 |
| Executor | 300 | 300/300 | Accuracy 1.0 (по 60/60 на класс) | ≥0.97 |
| Temporal | 300 | 300/300 | Accuracy 1.0 | ≥0.97 |
| Multi-task | 200 | TP 596 / FP 0 / FN 0 | F1 1.0, exact rows 200 | ≥0.95 |
| Multi-message scenarios | 500 | 500/500 PASS | 1.0 | ≥0.95 |
| Уточнения | 200 | 200/200 PASS | 1.0 | ≥0.95 |
| Voice | 200 | 200/200 PASS | 1.0; text/voice parity 1.0 | ≥0.95 |
| Anti-spam | 100 | 100/100 PASS | duplicate 0, leak 0, restored 0 | 100% |
| Cleanup | 50 | 50/50 PASS | restored 0 | 100% |
| `CLEAR-001..030` | 30 | 30/30 PASS | 100% | 30/30 |

## 4. Baseline 2.5.5.2 на исходном корпусе

Отчёт `docs/qa-256/baseline-benchmark-256.json` (detached worktree `6bfc861`, тот же корпус):

| Метрика | Baseline 2.5.5.2 | Candidate 2.5.6 |
|---|---:|---:|
| Labeled precision (held-out) | 0.878465 | 1.0 |
| Labeled recall (held-out) | 0.969412 | 1.0 |
| Casual false task rate | 0.138350 | 0.0 |
| Contrast accuracy | 0.80 | 1.0 |
| Executor accuracy | 0.89 | 1.0 |
| Temporal accuracy | 0.86 | 1.0 |
| Multi-task F1 | 1.0 | 1.0 |
| 30 screenshot examples FP (peer/owner) | 20 / 15 | 0 / 0 |

## 5. Свежий независимый естественный корпус `qa/corpus256_final`

После цикла исправлений создан отдельный корпус естественного русского языка с матом, сленгом, опечатками, обрывками, сарказмом, сменой темы и длинными диалогами; он не пересекается по нормализованному тексту с `qa/corpus256` и discovery-корпусом `qa/corpus256_independent` (0 пересечений, 0 нормализованных дублей). Manifest: `qa/corpus256_final/manifest.json`, SHA-256 `66917dbb0be24bb8b470ddad47bd5f605400f1aa795a9ba42220e91800f0aa6c`.

| Файл `qa/corpus256_final/` | Строк |
|---|---:|
| `labeled.jsonl` | 1353 (development 365, calibration 358, validation 315, held-out 315) |
| `temporal.jsonl` | 100 |
| `multitask.jsonl` | 80 |
| `clarifications.jsonl` | 60 |
| `scenarios.jsonl` | 40 |
| `voice.jsonl` | 60 |
| `antispam.jsonl` | 40 |
| `cleanup.jsonl` | 30 |

Результаты candidate 2.5.6 (`docs/qa-256/independent-final-256.json`), все заданные пороги пройдены:

| Проверка | Результат |
|---|---|
| Labeled full (1353) | TP 520 / FP 0 / FN 0 / TN 833; precision 1.0, recall 1.0, F1 1.0 |
| Labeled held-out (315) | TP 125 / FP 0 / FN 0 / TN 190; precision 1.0, recall 1.0 |
| Явные отложенные поручения | 300/300 = 1.0 |
| Casual FP | 0/533 = 0.0 |
| Decision accuracy (full / held-out) | 0.992609 / 0.987302 — 10/1353 и 4/315 строк `past_report` размечены как `ignore`, но lifecycle-контекст возвращает `COMPLETE_TASK`; ложных задач нет |
| Executor | 760/760 = 1.0 (OWNER 520, COUNTERPART 100, JOINT 60, THIRD_PARTY 80) |
| Temporal named / suite | 420/420 = 1.0 / 100/100 = 1.0 |
| Multi-task | 80 строк, TP 160 / FP 0 / FN 0, precision/recall/F1 = 1.0 |
| Clarifications | 60/60 = 1.0 |
| Scenarios | 40/40 = 1.0 |
| Voice | 60/60 = 1.0, parity 1.0 |
| Anti-spam | 40/40 = 1.0; duplicate 0, leak 0, restored 0 |
| Cleanup | 30/30 = 1.0; restored 0 |
| Cross-profile leakage | 0 |
| `qa/clear_scenarios_256.py` (`CLEAR-001..030`) | 30/30 PASS |
| `qa/clear_mass_256.py` | 9/9 PASS: 0/1/10/100/1000 задач, очереди/доставки 0, 1000 задач 3.625 c в замере |
| `qa/digest_quality_256.py` / `qa/voice_quality_256.py` / `qa/ux_audit_256.py` | PASS (синтетические/локальные проверки; live Telegram/Groq остаётся `NOT_VERIFIED`) |

Baseline 2.5.5.2 (`77b4933`) на том же `qa/corpus256_final` (`docs/qa-256/baseline-independent-256.json`):

| Метрика | Baseline 2.5.5.2 | Candidate 2.5.6 |
|---|---:|---:|
| Full labeled precision / recall | 0.850602 / 0.678846 | 1.0 / 1.0 |
| Held-out precision / recall | 0.857143 / 0.672 | 1.0 / 1.0 |
| Deferred recall (300) | 0.836667 | 1.0 |
| Casual FP rate (533) | 0.116323 (62 FP) | 0.0 (0 FP) |
| Executor accuracy | 0.656579 | 1.0 |
| Temporal suite accuracy | 0.79 | 1.0 |
| Multi-task F1 | 0.89375 | 1.0 |

## 6. Аудит корпусов и ограничения

`qa/audit_corpus_256.py` (`docs/qa-256/corpus-audit-256.json`) фиксирует:
- исходный `qa/corpus256`: 4016 labeled, 6166 строк во всех файлах, 0 точных дублей, но 144 группы нормализованных дублей (288 строк) и 1258 пар near-duplicate (Jaccard ≥0.8; 908 cross-split);
- discovery `qa/corpus256_independent`: 1730 labeled, 0 нормализованных дублей, 169 near-duplicate пар (106 cross-split);
- финальный `qa/corpus256_final`: 1353 labeled, 0 нормализованных дублей, 133 near-duplicate пар (91 cross-split), 0 пересечений с двумя другими корпусами;
- reconciled count: `labeled.jsonl` = 4016, manifest = 4016, все 10 файлов = 6166; файл, manifest, генератор и документация согласованы.

Ограничение: все метрики измерены на синтетических корпусах, а не на реальной переписке; фразы строятся по семействам шаблонов, поэтому 100% показывают выполнение сформулированных правил на этих данных, но не гарантируют качество на произвольной реальной речи. Реальные Telegram-клиенты, Groq ASR, внешний LLM и production-нагрузка требуют Live QA владельца и отдельного допуска; до этого Live QA остаётся `NOT_VERIFIED`.
