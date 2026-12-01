# Multitask V3 и временная привязка

BUG-MT-001/003: прежнее разделение опиралось на союзы/пунктуацию и первый parse. Новый ограниченный segmenter использует независимые конечные предикаты и контекстные морфологические альтернативы (например, «встречу»/«удали»), сохраняет отрицание/автора/цель/цитирование. Частицы «-нибудь/-либо/-то» не распадаются на ложные императивы. Disclaimed promise с «но» не становится твёрдым обязательством.

BUG-MT-002: owner legacy resolver мог повторно видеть весь исходник и заимствовать чужой срок даже после сегментации. Для нескольких действий этот обход отключён. У каждого действия свой Temporal, action key и task ID в существующем encrypted payload; jm_parts связывает общий source. Общий срок применяется только к явному all-items header; при no-punctuation ambiguity все неподтверждённые сроки NULL (NEEDS_CONFIRMATION, без push в STRICT).

BUG-MT-004: regex интерпретировал «в три часа дня» как 03:00, поскольку unit стоял до части суток. Исправлен порядок, отдельные Moscow/Yekaterinburg тесты подтверждают 15:00 без повторного timezone offset. Относительное время остаётся от original message time. Другие приблизительные периоды используют существующий documented Temporal contract; универсальное понимание времени не заявляется.

| Frozen test+holdout | Baseline | Candidate |
|---|---:|---:|
| Сценарии | 4804 | 4804 |
| Ожидаемые действия | 16804 | 16804 |
| Сохранённые действия | 8094 | 16568 |
| Action Count Exact Accuracy | 25.999% | 98.543% |
| Action recovery precision/recall/F1 | 80.541%/38.794%/52.366% | 100%/100%/100% |
| Temporal Binding Accuracy | 38.473% | 98.596% |
| Deadline Precision / Recall | 59.496%/21.477% | 100%/100% |
| Deadline leakage, absolute | 386 | 0 |
| False merge / false split | 74.001%/0.000% | 0/0 |
| Duplicate cases | 0 | 0 |

Эти метрики — сохранённые действия, сопоставленные по lemma overlap, а не точные character-boundary P/R/F1. Source bounds проверены отдельным тестом; exact boundary F1 NOT MEASURED. Матрица обязательных text/mock-Voice, edit/add/remove/due, отдельный cancel/done/delete/restart, source deletion и разные исполнители пройдена; lifecycle accuracy ограничена набором assertions, массовая статистика не выдумывается. Real ASR с отсутствующей пунктуацией NOT RUN.

Пример: «Купи продукты, отправь отчёт завтра в 15:00, оплати интернет» → три task ID, due NULL / завтра15:00 / NULL. «Купи продукты отправь отчёт оплати интернет в три часа» → три задачи, без произвольного срока. Команды/кнопки управления действуют независимо, групповой UI не навязывался.

[Raw candidate](qa-2452/multitask-candidate.json), [baseline](qa-2452/multitask-baseline.json). Воспроизведение: `python tools/evaluate_multitask_v3.py --splits test,holdout --output /tmp/mt.json`.
