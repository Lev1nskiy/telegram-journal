# Cross-Message Task Resolution V3 · 2.4.5.2 RC

Подтверждено до исправления: voice1 «Скинь документы по проекту», voice2 «Только завтра до трёх часов дня» → один task ID, due=NULL. Первопричины: time_fragment отвергал filler «только» и named refinements; old voice_context сохранял поздние TEXT, но не VOICE transcripts; nearby resolver требовал ровно одну задачу и не выбирал конкретный предмет среди Multitask.

Новый memory_context_v3.py встроен в существующий memory.observe; TEXT и VoiceProfile.complete используют один resolver и scheduler. Конечные намерения: SET/UPDATE/CLEAR_DEADLINE, UPDATE_CONTENT, CONFIRM/owner assignment, CANCEL/COMPLETE, CLARIFY/IGNORE. CREATE_TASK остаётся существующему admission pipeline. General-purpose semantic text rewrite не реализован: content refinement ограничен точным форматом PDF/DOC/XLSX/CSV/TXT/ZIP. Произвольная смена исполнителя на третье лицо не допускается.

Target selection: профиль/connection/chat/owner, исходные timestamp+message_id, active state, author, reply, noun-lemma subject match, one unambiguous candidate. Для cancel/complete без reply нужен полный предмет; bare time блокируется сменой темы. Последний task сам по себе недостаточен. При неоднозначности нет изменений/новой задачи/notification; refinement может ждать более ранний ASR.

Durability: зашифрованный state memory_cross_v3, ≤50 событий из выбранного окна и ≤1h (либо более короткий retention); text хранится только для ещё не применённых уточнений. source metadata обычных сообщений не дублирует переписку. Pending replay сортируется по original send time/id и выполняется после создания исходных задач, в том числе после restart или обратного ASR completion. Ключ связан с ja_cache для revoke/expiry. protected/ephemeral/low-quality/restricted reply не участвуют. Удалённые refinements очищаются и из нового state, и из старого voice_context.

Mutation: текущая SQLite transaction; исходный task ID сохраняется, отменяется старая доставка, обновляются task/legacy scheduler projection, related IDs и scoped outbox. Fingerprint уточнения предотвращает повторную мутацию/notice. Подтверждение уже подтверждённой задачи не порождает лишнее уведомление.

Temporal: relative dates от исходной реплики, не от ASR completion; clock-only refinement сохраняет ранее установленный календарный день. Moscow/Yekaterinburg, midnight, weekday/month date, clear/reschedule проверены. Утверждённый conversational example «завтра к трём»/«до трёх» интерпретируется как15:00 только в датированном task refinement; bare «в три» и прочие неподтверждённые часы остаются неоднозначными. Это явно заданная продуктовая конвенция, не автоматическое получение timezone из Telegram.

## Данные и сравнение

6 336 структурированных синтетических диалогов: train1056 / validation1344 / test1824 / holdout2112. 48 recurring frames, 11 категорий, 6 комбинаций text/voice, 2 зоны. Это не20k независимых естественных диалогов; lexical templates повторяются. SHA: [card](../nlp/v3/cross-context-card.json). Полные sequences/expected target/old-new states/due/notice counts сохранены. Регрессии reverse-ASR, restart, expiry, reply protection и scheduler дополнены отдельными настоящими SQLite tests с эмуляцией ASR.

| 3 936 test+holdout диалогов | Baseline2451 | Candidate ablated | С resolver после исправлений |
|---|---:|---:|---:|
| Reference accuracy | 27.951% | 45.833% | 100.000% |
| Enrichment precision | 100.000% | 63.636% | 100.000% |
| Enrichment recall | 27.951% | 29.167% | 100.000% |
| Temporal binding | 35.938% | 37.500% | 100.000% |
| Negative false updates | 0.000% | 0.000% | 0.000% |
| Sibling changes / duplicates | 0/0 | 0/0 | 0/0 |
| Notification count accuracy | 54.268% | 63.415% | 100.000% |

Первый frozen pass уже имел 100% корректных semantic updates, но 96 лишних acknowledgement notices (notification accuracy97.56%). Этот отчёт сохранён отдельно; после ремонта повтор на тех же данных не объявляется blind. Новый большой независимый natural corpus не проверен.

Depth5/10/20/50 измерен на validation240 dialogs; все короткие диалоги укладываются в5 событий, поэтому эти результаты **не доказывают** оптимальную глубину реальной переписки. Выбрана selective reference resolution с hard cap50/1h и пользовательским меньшим окном, без постоянного анализа архива. [Depth report](qa-2452/cross-depths.json).

NLP training остаётся локальным V3 из model card, cloud/private data не используются. Отдельный обучаемый reference classifier не внедрён: переходы, scope и даты детерминированы и проверяемы; контекстный набор служит evaluation, не превращается в некорректные standalone text labels. Это ограничение требований к новому ML context retraining, а не выдуманный training result.

Real Groq и клиентский Live QA NOT_TESTED. По прямому решению владельца Live QA не блокирует переход к следующему этапу; это не превращает его в PASS. VPS не обновлялся.

## Воспроизводимость обучения

После интеграции resolver повторно выполнены все7 V3 training ablations на том же train/validation вне VPS. Safe JSON inference parity PASS; artifact SHA вновь c930fcc9e34d737a92accfd70a23dcc6376ed378bd3e493d5c93966a1f851e1c, то есть детерминированный context layer не требует менять веса standalone NLP. Это повторное обучение существующего классификатора, не обучение нового context-reference classifier.
