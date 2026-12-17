# Memory False Negative Report — 2.5.7.1 RC

## Контекст
Использован замороженный независимый holdout `qa/memory_257/holdout.jsonl` (1200 строк) без настройки правил под него. 2.5.7.1 не меняет Memory 2.0; метрики совпадают с подтверждёнными 2.5.7: Precision **1.0000**, Recall **0.9777**, FPR **0.0000**, mandatory **32/32**.

## Все 12 False Negative (539 положительных)
| # | Категория | Текст | Reason code | Decision |
|---|---|---|---|---|
| 1 | task_joint_agreement | Мы договорились в следующую пятницу встретиться | PAST_NARRATION_NO_INDEPENDENT_ACTION | IGNORE |
| 2 | task_joint_agreement | Мы договорились утром созвониться | PAST_NARRATION_NO_INDEPENDENT_ACTION | IGNORE |
| 3 | task_joint_agreement | Мы договорились вечером созвониться | PAST_NARRATION_NO_INDEPENDENT_ACTION | IGNORE |
| 4 | task_joint_agreement | Мы договорились через неделю встретиться | PAST_NARRATION_NO_INDEPENDENT_ACTION | IGNORE |
| 5 | task_joint_agreement | Мы договорились сегодня созвониться | PAST_NARRATION_NO_INDEPENDENT_ACTION | IGNORE |
| 6 | task_joint_agreement | Мы договорились вечером встретиться | PAST_NARRATION_NO_INDEPENDENT_ACTION | IGNORE |
| 7 | task_joint_agreement | Давай созвонимся | NO_JOINT_AGREEMENT | IGNORE |
| 8 | task_joint_agreement | Мы договорились без пятнадцати восемь встретиться | PAST_NARRATION_NO_INDEPENDENT_ACTION | IGNORE |
| 9 | task_owner_commitment | Я через час вызову мастера | CONVERSATION | IGNORE |
| 10 | task_owner_obligation | Надо отправить письмо | UNASSIGNED_NECESSITY | IGNORE |
| 11 | task_typo | олати счёт сегодня | CONVERSATION | IGNORE |
| 12 | task_typo | выниси мусор через два дня | CONVERSATION | IGNORE |

## Категории причин
1. **Совместные договорённости / past narration (8 из 12):** конструкции «Мы договорились … встретиться/созвониться» и «Давай созвонимся» относятся к `PAST_NARRATION_NO_INDEPENDENT_ACTION`/`NO_JOINT_AGREEMENT`: правило считает договорённость описанием прошлого, а не поручением с независимым действием. Это пограничная продуктовая семантика, а не случайная ошибка парсера.
2. **Обязательство владельца (1):** «Я через час вызову мастера» — `CONVERSATION`/недостаточная определённость действия без явного императива/контекста.
3. **Неадресованная необходимость (1):** «Надо отправить письмо» — `UNASSIGNED_NECESSITY`: нет явного исполнителя; по контракту 2.5.7 такие фразы могут игнорироваться, чтобы не создавать ложные задачи.
4. **Опечатки с искажением глагола (2):** «олати счёт сегодня», «выниси мусор через два дня» — typo rescue ограничен и не восстанавливает глагол, если расстояние/эвристика не проходят порог.

## Решение
Правила и веса памяти не изменялись, чтобы не рисковать Precision=1.0/FPR=0 на holdout; 12 ошибок классифицированы для будущего development-корпуса и отдельного согласованного улучшения. Regression 2.5.7 подтверждает отсутствие ухудшения обязательных сценариев; mandatory 32/32 PASS.
