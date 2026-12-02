# 2.5.0 RC — Deep Search V2 & Journal Intelligence Core

Основа — исправленная опубликованная 2.4.8 `495ae861b228b8e67467dfb6037b2fac3e10bc11`. Ветка `release/servercheap-2.5.0`, [Draft PR #15](https://github.com/Lev1nskiy/telegram-journal/pull/15) в `release/servercheap-2.4.8`. PR не merged, auto-merge не включён, production не менялся. Последняя подтверждённая владельцем production-версия — 2.4.7 `c4a3462`.

Реализованы локальные смысловые эмбеддинги E5 INT8, гибридный поиск с сохранением exact/fuzzy, зашифрованный персистентный индекс и bounded background jobs, инкрементальная обработка версий/расшифровок, Native Search UI с фильтрами, источником/контекстом/историей, diagnostics/rebuild и минимальные общие Intelligence Core контракты. UI/task/settings/files и существующая Memory/Voice/Broadcast используются повторно.

Релиз добавляет protected model registry и отдельную root-установку весов без runtime-download. Установщик допускает только точный authentic 2.4.8 baseline; проверяет модель от имени journal до остановки старой службы. Migration создаёт только добавочную схему; индекс строится после запуска. Rollback сохраняет исходники, ключи, transcripts, текущие задачи и историю объявлений, отменяя производную поисковую очередь. Возврат на 2.4.8 не заменяет базы старой копией.

В ходе QA исправлены: унаследованный умолчанием `umask 077` каталог весов 0700; потеря аудио file_id при сохранении разрешённого Voice transcript; неправильное состояние READY сразу после rebuild/revoke; отсутствие expiry index; обработка короткого повреждённого authenticated envelope; связанные native navigation regressions. Проверки подписей, manifest и прав родителей не отключались.

Архитектура и использование: [Deep Search](DEEP_SEARCH_V2.md), [архитектура](SEARCH_ARCHITECTURE.md), [lifecycle](SEARCH_INDEX_LIFECYCLE.md), [Core](JOURNAL_INTELLIGENCE_CORE.md), [модели](EMBEDDING_MODEL_RESEARCH.md), [ресурсы](SEARCH_BENCHMARK.md), [QA](QA_2_5_0.md), [готовность](DEPLOYMENT_READINESS_2_5_0.md), [ручная установка](SERVERCHEAP_2_5_0.md).

Structured `release_notes.json` версии `2.5.0 RC` содержит только реализованные функции и ограничения. Автообъявление создаётся только после подписанного фактического deployment receipt. В real-systemd стенде проверены объявления 2.4.8 и 2.5.0, общий signing key и отсутствие дубля после rollback/reupgrade. API_ACCEPTED — техническое принятие mock API, не прочтение человеком.

Качество: independent scientific holdout hybrid Recall@5 0.6182 против прежних 0.0447; желаемые 0.85 не достигнуты. Нет гарантии отсутствия нерелевантных смысловых совпадений. Дополнительный idle-memory target 350 MiB также не достигнут. Полные измерения, границы и причины выбора опубликованы честно. OCR, текст внутри документов, новая ASR по запросу, Smart Follow-up, Document Intelligence, Group Agent и Mini App остаются planned.

Полный финальный SHA подтверждается head PR и итоговым внешним отчётом после завершения Actions. Нельзя считать результаты ancestor SHA автоматической проверкой изменившегося дерева. Git manifest формируется из raw Git blobs, затем проверяются checkout/archive, три NLP-модели, registry и цепочка authentic baselines; веса ONNX/tokenizer проверяются отдельно по pinned SHA/size.
