# Memory Regression Report — 2.5.7.1 RC

- Источник: `qa/memory_quality_257.py --baseline-root <2.5.6.2> --candidate-root . --data-dir qa/memory_257 --splits holdout`.
- Holdout rows: **1200**; baseline 2.5.6.2: Precision 0.954111, Recall 0.925788, FPR 0.036309; candidate 2.5.7.1: Precision **1.000000**, Recall **0.977737**, FPR **0.000000**; TP/FP/FN/TN = 527/0/12/661.
- Mandatory: **32/32**; failed: [].
- Hard positive recall 0.969697, hard-negative FPR 0.000000.
- Сохранены: «Дай бог», контрпримеры с реальным императивом, пожелания/эмоции/цитаты/пересказы/гипотезы/третьи лица/вопросы/сарказм, ненормативная лексика в реальных поручениях, мультизадачи, сроки, контекстные уточнения и отмена, исполнители, feedback «Это не задача» (scope owner/chat/cid, без plaintext), legacy cleanup только диагностика, изоляция профилей.
- `qa/test_intelligence_257.py` и `qa/test_security_257.py` входят в полную регрессию; изменений ожиданий 2.5.7 нет.
- Ограничение: 12 FN описаны в MEMORY_FALSE_NEGATIVE_REPORT.md; real production memory не проверялась вне синтетики.
