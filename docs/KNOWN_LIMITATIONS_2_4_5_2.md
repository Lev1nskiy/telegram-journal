# Известные ограничения 2.4.5.2

1. Финальное NLP качество не подтверждено новым большим blind корпусом: первый holdout обнаружил ошибки, postrepair повтор не независим. Малый challenge также после анализа стал регрессией. 37 пропусков в основном наборе остались.
2. Binary V3 recall на новых non-context семьях около 44%, поэтому модель используется только как защитный suggestion veto. Нельзя обещать универсальное понимание русского языка/сарказма.
3. V3 action frames повторяются между splits; near-duplicate ratio высок, ordinary-chat и object-list/goal coverage недостаточны. Число строк не равно разнообразию реальной речи.
4. Morph/fuzzy ranking локален окну 1500 версий, snapshot ограничен100; semantic retrieval отсутствует. No plaintext persistent index.
5. При неоднозначном сроке сохраняется silent NEEDS_CONFIRMATION без due; пользователь должен проверить /tasks. Число конечных предикатов ограничено12, текст6000, длинная транскрипция сохраняет прежние sentence/resource limits. Все сложные subordinate конструкции не покрыты.
6. Reordering/перефразирование action body в edit может требовать part-position fallback. Action key не универсальный semantic identity resolver. Terminal tasks не реактивируются.
7. 25–100 одновременных cold command bursts превышают ориентир P95<1s в этом стенде; точная production capacity не установлена. Нужен admission/capacity тест до расширения числа пользователей.
8. Реальный Groq, WER/CER, текущая Free/ZDR организация, production сервер/данные не проверялись; платного fallback и отдельного Voice permission flow нет.
9. 1/6/24h стабильность не заявляется без завершённого отчёта; прерванные из-за правок прогоны не PASS. Нет внешнего независимого security audit.
