# Реальные измерения поиска 2.5.0

Все числа ниже относятся к `b1d8e96b0cc623f609f33c327493000c2bd249ad`, [Actions 46853149404](https://github.com/Lev1nskiy/telegram-journal/actions/runs/46853149404). После этого менялись диагностика и защитные проверки; эти числа не объявляются измерением нового дерева. Для каждого последующего опубликованного head workflow запускается повторно; финальные JSON и точный SHA находятся в его artifacts, итоговой сводке PR и переданном владельцу отчёте.

Использованы настоящие pinned E5 INT8/Tokenizer/ONNX, SQLite/WAL, HMAC/Fernet, production-формат источника, SearchIndexManager и HybridSearchProvider. Синтетические короткие источники со ссылочными номерами применяются **только для нагрузки**, не для оценки качества. Bulk seed обходит admission gate ради 100k stress; штатный лимит архива остаётся 50k. Все профили/ключи созданы специально для QA.

| Источники | Построение, с | Hybrid p50/p95/p99, с | Semantic p95, с | Peak RSS, MiB | DB+WAL, MiB | CPU всего, с |
|---:|---:|---|---:|---:|---:|---:|
| 100 | 0.504 | 0.0261 / 0.0269 / 0.0564 | 0.0078 | 535.9 | 4.7 | 2.741 |
| 1000 | 4.510 | 0.2269 / 0.2341 / 0.2741 | 0.0476 | 539.1 | 9.5 | 17.294 |
| 10000 | 128.977 | 1.7372 / 1.7569 / 1.8478 | 1.0914 | 538.3 | 60.3 | 323.383 |
| 50000 | 240.909 | 2.8373 / 2.8814 / 2.9136 | 2.5258 | 542 | 282.9 | 579.885 |
| 100000 | 1289.162 | 11.6655 / 11.7301 / 11.7395 | 10.9896 | 540 | 560.6 | 3039.089 |

Raw: [100](qa-250/resources-100.json), [1000](qa-250/resources-1000.json), [10000](qa-250/resources-10000.json), [50000](qa-250/resources-50000.json), [100000](qa-250/resources-100000.json). Каждый JSON содержит platform/CPU, pinned model, RSS до загрузки/после/после индекса, CPU seconds, IO counters, логический SQLite size, disk с WAL, cold load, initial/incremental/rebuild/recovery/delete/restore и latency p50/p95/p99. Один CPU thread модели; разные runner/CPU исключают вывод о строгом линейном коэффициенте между строками.

Во всех пяти прогонах выполнены: начальное построение, изменение источника, реальный abrupt exit дочернего процесса после durable lease, reopen SQLite/WAL с явно ускоренным истечением lease, полный rebuild, каскадное удаление и SQLite backup/restore исходным ключом. Для 100k crash recovery 0.0286 с; это восстановление одной работы после lease, не восстановление всего индекса за это время. Зашифрованный age restore и реальный установщик проверяются отдельно в systemd/integrity QA.

30 hybrid и 15 semantic запросов на размер — небольшой воспроизводимый timing sample, p99 не является гарантией tail latency VPS. Peak RSS — главный измерительный процесс; crash-child не загружает модель, его память не включена в ru_maxrss. CPU и IO охватывают полный parent benchmark, а не только начальное построение. Swap/продолжительный soak 1/6/24h и реальные пользовательские архивы не измерялись. Время bulk seed, модели и файлов записано отдельно. Веса занимают около 129 MiB дополнительно к базе.

10k hybrid p95 <2 с и measured peak <700 MiB в этом прогоне достигнуты. Дополнительный idle ≤350 MiB не достигнут: загруженный encoder занимает около 500 MiB процесса даже без архива. 100k sequential encrypted scan занимает около 11.7 с; для интерактивной работы такого размера потребуется иная стратегия индекса, а не обещание мгновенного поиска. Поднимать штатный archive cap до 100k этот тест не разрешает.

Первый прогон `2c91d61` обнаружил лишний полный обход `DELETE ... expires` на каждом batch. Добавлены expiry/covering indexes. На 10k логические read_chars снизились с примерно 211 GB до 3.53 GB; **это не физические чтения диска**. Physical read_bytes порядка 1.37 MB в обоих случаях благодаря page cache. Полный benchmark write_bytes включает WAL, rebuild и backups, поэтому не равен размеру готового индекса.

Отдельный `search-integration-250.yml` измеряет реальный Runtime: A индексирует 50k, B делает native search/commands, C проходит mock ASR→Memory→Transcript, D принимает правку/delete и explicit archive deletion, администратор запускает mock broadcast. Фиксируются command p50/p95/p99, event-loop lag, RSS, CPU, worker/queue metrics, фактический прогресс A, задача Voice и четыре API_ACCEPTED. Это proof параллельного конвейера, а не живого Telegram/Groq. Итоговый JSON содержит собственный SHA; первоначальные неуспешные запуски сохранены в истории Actions.

Для `95d4a5d7ad1a5edb4dceeb388fa34bc3c22029ae` [integration PASS](https://github.com/Lev1nskiy/telegram-journal/actions/runs/46880482954): 30 интерактивных команд p50/p95/p99 = 1.0136/1.0261/1.0290 с; event-loop lag p95 1.81 мс; total peak RSS557.8MiB; wall32.39с/CPU15.27с. A успел индексировать1356 из50000, одновременно B искал, C создал одну настоящую Voice-задачу и сохранил transcript, D прошёл edit/delete/explicit archive deletion, mock broadcast получил4 API_ACCEPTED. Handler/search errors0. [Исходный JSON](qa-250/runtime-concurrency.json). Это завершённый interactive sample при незавершённом A, полный A build измеряется отдельно.

Воспроизведение на Linux/Python 3.12 после установки `requirements.lock` и `psutil==7.2.2`:

```bash
python qa/benchmark_search_250.py --size 10000 --work /tmp/journal-search-bench --output /tmp/journal-search-results/resources.json
```

```bash
python qa/benchmark_search_runtime_250.py --work /tmp/journal-search-runtime --output /tmp/journal-search-results/concurrency.json
```

Для каждого нового запуска нужен свежий синтетический work-каталог. Продуктовый runtime использует защищённый root-owned model store; scratch assets benchmark проверяются по тем же pinned hashes, но не выдают /tmp за production-поставку.
