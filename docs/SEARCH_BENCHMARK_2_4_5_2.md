# Deep Search 2.4.5.2

Exact word/phrase → normalized substring/all terms (старый контракт) → леммы pymorphy3 → bounded Damerau–Levenshtein RapidFuzz 3.14.6. Fuzzy отключён для слов короче 5 букв; distance≤1, для length≥9 ≤2 и relative≤.2. Все термы должны совпасть. Регистр и е/ё нормализуются.

Новый открытый индекс не создаётся. Расшифровка только scoped разрешённых версий, до 1500 за окно, snapshot до 100 message IDs в encrypted session, revalidation owner/scope/retention/restriction перед каждым показом. Лучший match версии дедуплицируется по message. Ranking стабилен внутри окна; глобальная релевантность всего неограниченного архива не обещается, последующие окна идут keyset pagination. Files/download handler сохранён.

50 synthetic документов, 40 запросов; по пять релевантных документов на запрос, максимальный P@10=.5.

| Метрика | Baseline | Candidate |
|---|---:|---:|
| P@5 | 0.550 | 1.000 |
| P@10 | 0.275 | 0.500 |
| Recall@10 | 0.550 | 1.000 |
| MRR / nDCG@10 | 0.550/0.550 | 1.000/1.000 |
| Zero results | 45.0% | 0.0% |
| P50/P95/P99 handler, ms | 9.16/16.38/18.57 | 9.73/15.00/91.32 |
| Peak process RSS MiB | 40.01 | 64.39 |

Набор мал и контролируем, timings разделяют host с soak. Raw category metrics и ответы: [candidate](qa-2452/search-candidate.json), [baseline](qa-2452/search-baseline.json). Revoke-between-pages, old versions/deleted/captions, HTML escape, scope isolation, short-word negatives проверяются unittest.

Semantic search **не реализован/не включён**. Рассмотрены [multilingual-e5-small](https://huggingface.co/intfloat/multilingual-e5-small) и [multilingual MiniLM](https://www.sbert.net/docs/sentence_transformer/pretrained_models.html). Полноценная оценка русского retrieval, runtime/index encryption/retention/worker budget не выполнена; без неё новые weights/index/runtime в production-кандидат не добавлены. Это отсутствие проверенного преимущества, не доказательство невозможности на 4GB VPS. Запрос «оплата сервера» не обещает находить «продлить хостинг». Внешних embedding API нет.
