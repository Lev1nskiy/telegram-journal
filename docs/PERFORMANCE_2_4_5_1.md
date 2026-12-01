# Производительность 2.4.5 → 2.4.5.1

Linux Debian 13/Python 3.12.14, HTTPX MockTransport, synthetic accounts/SQLite. Это доступная рабочая среда, не ServerCheap 2 vCPU; одновременно выполнялись отдельные synthetic проверки и soak. Сравнение paired/subprocess, но shared-host шум и конкуренция фоновых задач не исключены. Один короткий прогон каждого уровня, статистической мощности для capacity/SLA недостаточно.

| Профилей | Baseline /version p95, мс | Candidate /version p50 / p95 / p99, мс | Baseline / candidate Peak RSS, МиБ | Candidate CPU process, % |
|---:|---:|---:|---:|---:|
| 2 | 73.4 | 20.3 / 70.4 / 70.4 | 66.2 / 66.6 | 9.4 |
| 5 | 244.9 | 146.8 / 247.2 / 247.2 | 69.0 / 69.1 | 16.0 |
| 10 | 519.2 | 266.2 / 516.7 / 516.7 | 69.6 / 69.6 | 29.7 |
| 25 | 1260.6 | 650.5 / 1201.5 / 1250.7 | 70.4 / 69.9 | 46.1 |
| 50 | 2412.8 | 1277.8 / 2427.3 / 2528.1 | 72.4 / 70.6 | 59.6 |
| 100 | 4784.6 | 2850.8 / 5100.4 / 5300.0 | 76.8 / 71.6 | 68.8 |

Ориентир p95 до 1 с достигнут на 2/5/10 профилях, **не достигнут на 25/50/100** в обеих версиях. Нельзя объявлять релиз подходящим для 100 production-аккаунтов на основании факта завершения прогона. CPU process % — process_time/wall, не измерение загрузки целевого VPS. Peak RSS включает прогретую морфологию/фикстуры, не является RAM бота сразу после запуска.

Параллельный mixed batch проверил входящие/правки/удаления. Сохранён один polling и независимые workers. При 45-секундной задержке одного получателя второй отвечает за 24.1 мс (baseline 27.4 мс).
Это один controlled-delay опыт; реальные Telegram/Groq задержки не измерялись. На 100 профилях inbox в конце пуст, но snapshot outbox содержит 13 ещё ожидающих записей: это не тест полного осушения outbox, эти строки остаются durable. Scheduler/concurrency/restart отдельно проверяются unit/integration tests; слово «все очереди пусты» здесь не утверждается.

## Memory pipeline stress

| Сообщений | Профилей | Задач baseline / candidate | False notices baseline / candidate | Candidate wall / CPU, с | Candidate Peak RSS, МиБ |
|---:|---:|---:|---:|---:|---:|
| 1000 | 5 | 10 / 10 | 0 / 0 | 5.77 / 6.18 | 112.4 |
| 5000 | 5 | 50 / 50 | 0 / 0 | 30.21 / 36.06 | 126.7 |
| 10000 | 5 | 100 / 100 | 0 / 0 | 77.98 / 99.77 | 133.2 |

Контрольная смесь 99% ordinary/1% task, bounded corpus из development synthetic data, не независимая оценка живой precision. Missing tasks/false auto/proposals/errors=0, integrity/isolation PASS в каждом прогоне обеих версий. Raw JSON включает количество уведомлений, очереди, CPU/RSS и timestamps.

NLP validation/test classify-only на прежнем development corpus: candidate p50 0.113 мс, p95 0.364 мс, p99 0.607 мс; baseline 0.101/0.352/0.585 мс. Это преимущественно короткие закэшированные синтетические сообщения; не latency всех контекстов/облака.

## Soak

Отдельный 900-секундный core soak использует реальный Runtime, 10 профилей, синтетические команды, HTTPX mock. Python runtime source hashes проверяются до/после. Он не выполняет реальную voice транскрибацию, не заменяет долгий live voice soak и не доказывает отсутствие всех утечек. Итог приведён в `qa-2451-soak.json` и текущем QA.

60 минут / 6 часов / 24 часа — NOT RUN. Динамика WAL/SQLite, открытых соединений и временного аудиохранилища за эти интервалы не измерялась. Мок ASR concurrency/отказов прошёл, реальная cloud latency/WER/CER — NOT RUN. Предыдущий совмещённый 900-секундный опыт был прерван при обнаружении NLP-ошибок и не считается PASS; опубликован отдельный завершённый прогон финального runtime.

[Машинный paired load](qa-2451-performance.json) · [baseline stress](qa-2451-stress-baseline.json) · [candidate stress](qa-2451-stress-candidate.json).

```bash
python tools/benchmark_stability_2451.py --baseline-dir /path/to/authentic-2.4.5 --soak 0 --output /tmp/performance.json
python qa/soak_core_2451.py --seconds 900 --output /tmp/soak.json
```

`--soak 0` отключает длительную часть paired runner; поля `soak_candidate`/`soak_baseline` в этом коротком отчёте — одиночные итерации, их нельзя выдавать за 15-минутные прогоны. Полный 900-секундный отчёт хранится отдельно.

Первоначальный 900-секундный прогон завершён (8880 accepted/processed, integrity PASS), но RSS вырос 41.35→129.01 МиБ. Обнаружено неограниченное сохранение истории `key_for` в MagicMock самого benchmark. Этот замер не доказывает стабильную RAM приложения. Harness изменён на plain replacement без истории вызовов; повторный замер публикуется отдельно. Исходный результат сохранён в [raw instrumentation report](qa-2451-soak-original-instrumentation.json).

Короткая paired нагрузка повторена после финального first-live исправления. Authentic baseline использует собственный исходный test harness, candidate — исправление истории key lookup mock; поэтому измерения RSS/CPU включают различие инструмента и не изолируют только runtime. Сравнение остаётся ориентировочным.

## Завершённый финальный 15-минутный прогон

Финальный runtime source не изменился в течение 900.74 с; 10 synthetic profiles, 8870 команд, accepted=processed=8870, SQLite integrity PASS. p50/p95/p99=536.5/908.6/918.6 мс. CPU process 15.3%, Peak RSS 57.53 МиБ. Inbox в конце пуст, snapshot outbox содержит 10 durable записей.

RSS наблюдений вырос 41.29→57.04 МиБ, число открытых profile connections оставалось 16, число зарегистрированных coroutine ограничено. Удаление истории key lookup из MagicMock существенно уменьшило артефакт первоначального измерения (до 129 МиБ), но оставшийся рост **не объявляется устранённой утечкой или доказанной стабильной RAM**. Harness продолжает хранить историю отправок для latency; вклад приложения и наблюдателя не разделён. Нужен дальнейший bounded-observer/длительный профилирующий QA. Это ограничивает production sign-off, не отменяя фактические PASS integrity/processing/source provenance.

[Final raw soak](qa-2451-soak.json). Промежуточный прогон, во время которого исправлялся first-live voice cutoff, получил source_unchanged=false и исключён из результатов финального кода; он не засчитан как PASS.
