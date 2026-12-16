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

Отдельно: 30 обязательных сценариев `CLEAR-001..030` (`qa/clear_scenarios_256.py`) и Shadow Mode (`reminders_shadow.py`, `docs/REMINDERS_SHADOW_REPORT_256.md`).

## 2. Команды воспроизведения

```bash
python qa/build_reminders_benchmark_256.py
python qa/benchmark_reminders_256.py --output reports/benchmark-256.json
python qa/clear_scenarios_256.py --output reports/clear-scenarios-256.json
```

## 3. Фактические результаты Reminders Engine 2.0

Полный отчёт: `docs/qa-256/benchmark-256.json` (Windows portable functional; не Linux performance proof). Все пороги пройдены.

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

## 4. Baseline 2.5.5.2 на том же корпусе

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

Ограничение: метрики измерены на синтетическом корпусе, а не на реальной переписке; они подтверждают отсутствие регрессий и выполнение сформулированных правил, но не заменяют Live QA владельцем.
