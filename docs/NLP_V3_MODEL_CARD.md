# NLP V3: модель и фактическая оценка

Обучение вне production. Train 20268, validation 2106; семь ablations: word LR, char LR, word+char LR C=.5/1/2, sigmoid-calibrated LinearSVC, morphology+role hybrid LR. Выбран `morph_hybrid_lr`, threshold 0.7 по validation precision/recall, без чтения holdout скриптом обучения. [Полный training report](../nlp/v3/training-report.json) содержит PR-AUC, Brier, confusion matrices и время всех экспериментов. sklearn нужен только для обучения; runtime использует bounded checksummed gzip JSON, без pickle. Float-parity с sklearn пройдена (<1e-8).

V3 имеет право только отклонить learned suggestion старой intent-v1, не продвигать conversation в create и не обходить semantic gate. Rules/context по-прежнему являются основным механизмом. Некалиброванный score не является вероятностью реального поручения.

| Full pipeline: 8 274 test+holdout сценария | Baseline | После исправлений |
|---|---:|---:|
| TP | 1856 | 3269 |
| FP | 373 | 0 |
| FN | 1456 | 43 |
| TN | 4589 | 4962 |
| Precision | 83.2660% | 100.0000% |
| Recall | 56.0386% | 98.7017% |
| F1 | 66.9915% | 99.3466% |
| False notices / 1000 negative | 75.171 | 0.000 |

Первый candidate holdout прогон имел 462 ложных уведомления: он не скрыт [first evaluation](qa-2452/nlp-first-evaluation.json). После анализа исправлены tokenization/uncertainty scope, вежливая impersonal request и attention-only imperative. Поэтому [postrepair](qa-2452/nlp-postrepair.json) является повторной оценкой на известных данных, **не независимым финальным подтверждением качества**. 37 пропусков остались: 21 multi-turn и 16 commitment. Полнота предложения/подтверждения и invalid/valid suggestions приведены отдельно; при отсутствии предложений precision=N/A.

Standalone V3 binary model на non-context rows: precision 99.702%, recall 43.576%, F1 60.646%. Высокая validation F1 не перенеслась на новые семьи; модель не выбрана как замена всего классификатора. Confusion матрица и реальные ошибки опубликованы. Ассignee accuracy 100.0% условна на созданных задачах, не учитывает нераспознанные поручения.

Первый новый challenge: precision 96.15%, recall 100%, 1 false create + 1 silent false suggestion; после ремонта 25 TP/0 FP/0 FN/34 TN. Это development evidence, не основание заявлять 99% на естественной переписке. Необходим новый blind корпус с внешней разметкой и более широкая ordinary-chat выборка. Полный production GO пока не выдан.

Команды: `python tools/evaluate_intelligence_2452.py --source . --output /tmp/nlp.json`; тот же скрипт с `--source /path/to/authentic-2451` использует идентичные frozen rows и настоящий старый runtime.
