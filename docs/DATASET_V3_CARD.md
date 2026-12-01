# Dataset V3

Только синтетические данные. Основной набор: 30648 строк, 48 повторяющихся action frames, 86 семейств. Train 20 268, validation 2 106, test 3 534, отдельный frozen holdout 4 740. Классы: 20 184 negative / 10 464 positive. Разделение по семейству дискурсивного шаблона, нормализованных дублей/конфликтов и exact cross-split пересечений нет. SHA и полный аудит: [card](../nlp/v3/dataset-card.json), [audit](qa-2452/dataset-audit.json).

Training-only supplement из 768 polite-reminder примеров добавлен после анализа validation, до первого holdout evaluation. Holdout SHA неизменен. Нельзя считать факторализованные примеры независимыми естественными диалогами. В sampled near-duplicate audit V3 81/400 eval строк имеют train-соседа с ratio≥95; общие action frames создают риск переоценки качества. Обычной переписки всего 216 строк: это явный пробел, а не доказательство покрытия повседневной речи. Ориентир 70k не достигался поверхностным размножением строк.

Multitask extension: 12 484 структурированных сценария: train 3 360 / validation 4 320 / test 2 880 / holdout 1 924. Эталонные slots/границы/даты создаются независимо от runtime parser; два часовых пояса. Локальный/общий/разный/неопределённый срок, 2–5 действий, ASR-like/no punctuation, смешанные части. Object/goal controls только 4 — существенное ограничение. [MT card](../nlp/v3/multitask-card.json).

Новый challenge: 57 вручную написанных этим же разработчиком сценариев. Первый результат сохранён, затем найденные farewell/reported-speech ошибки исправлены и отдельно перепроверены. После этого challenge является регрессией, не новым blind holdout. Независимый внешний аудит не проводился.

Воспроизведение: `python tools/build_memory_v3.py`, `python tools/build_multitask_v3.py`, `python tools/audit_dataset_v3.py --output /tmp/dataset-audit.json`. Генераторы запрещают тихую замену уже зафиксированного holdout/MT набора. Семантическая разметка остаётся авторской и требует дальнейшего независимого QA; структурная валидация не доказывает смысловую правильность каждой строки.
