# Измерение моделей

qa/benchmark_llm_251.py проверяет SHA и размер backend/весов, запускает настоящий llama-server CPU с одним inference и одним потоком. Контекст 512/1024/2048/4096. Одновременно загружена одна модель на runner. Исследовательский cgroup: MemoryHigh1536M, MemoryMax1792M, swap0, CPUQuota100%, Nice10. Это не production бюджет и не полный лимит памяти всей VM.

Отчёт содержит source_commit, model/backend SHA, prompt revision/SHA, corpus SHA, split, schema validity, intent/assignee accuracy, creation precision/recall/F1, latency p50/p95/p99, cold start, idle/steady/peak RSS, CPU, cgroup MemoryCurrent/Peak и отдельный streaming TTFT. Первый prompt не записывал часть новых метрик; их нельзя задним числом приписывать старому запуску. VmHWM учитывает промежуточные пики процесса. RSS mmap и memory.current расходятся: часть общих файловых страниц могла быть учтена вне cgroup при загрузке. Один MemoryMax не доказывает, что совокупный VPS поместился в RAM.

Первый development-прогон: Actions47030147554, коммит30b894e, prompt v1, 12 примеров на окно. При2048 valid rate: Qwen0.8=.8333, Qwen0.6=.1667, Qwen2B=.0833, SmolLM2=0; creation recall у всех0. P95 соответственно12.29/11.38/28.87/24.45с. Это малый диагностический набор, не репрезентативное доказательство полезности.

Prompt v2 изменён только по development; синтетические структурированные ответы сохраняются только для development. Validation, frozen_holdout и adversarial оцениваются отдельно, без последующей настройки prompt по ним. Полный lifecycle baseline покрывается регрессией; одиночный classify в model report — только отдельная сравнительная метрика, не вся Memory-система.

Воспроизведение: python qa/benchmark_llm_251.py --model qwen35-08-q4 --work /tmp/model --output /tmp/report.json --split frozen_holdout --per-window 0 --windows 2048 --constrained. Ограниченный запуск разрешён только на одноразовом GitHub-hosted runner. PASS выполнения benchmark не означает PASS качества. Качество до независимого аудита меток остаётся предварительным.
