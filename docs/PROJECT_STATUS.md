# Current candidate — 2.4.6 RC

2.4.5.2 is published as PR #11 at `636a20cb88a427b392017191150339fd00016f6a`; its original automated evidence remains under `qa-2452`. 2.4.6 adds the approved Notification UI 2.0 and Task Manager design. Evidence and limitations: [QA_2_4_6](QA_2_4_6.md). No production access/deploy or merge. Live QA is not a prerequisite for further development by explicit owner decision; Telegram client acceptance stays NOT_TESTED.

# Статус 2.4.5.2 RC · 01.12.2026

246/257 unittest, migration/rollback, 16 simulated installer и age synthetic restore пройдены. Memory/Context/Multitask/Search bugfix реализованы. Independent final NLP confidence и real2452 Live QA не подтверждены; production GO не выдан. VPS2.4.5.1 не изменялся. [QA](QA_2_4_5_2.md), [readiness](DEPLOYMENT_READINESS_2_4_5_2.md).

Ниже — исторические результаты2451.

# Статус 2.4.5.1 RC · 01.12.2026

218/218 unittest PASS (199 адаптированных существующих + 19 новых), 0 FAIL/SKIP. Memory/Voice автоматические и постоянные, отдельных разрешений модулей нет. Исправлены подтверждённые lifecycle/admission/NLP/installer дефекты. Синтетические миграция/откат, реальный age roundtrip, runtime stress и namespace installer failure-injection пройдены.

Реальные Groq ASR/WER/CER, Ubuntu/systemd install, production DB/restore и полный Live QA не выполнены. GO для контролируемого RC QA; автоматическое production обновление не выполняется. [QA](QA_2_4_5_1.md), [производительность](PERFORMANCE_2_4_5_1.md), [допуск](DEPLOYMENT_READINESS_2_4_5_1.md), [релиз](RELEASE_2_4_5_1.md), [установка](SERVERCHEAP_2_4_5_1.md).

Финальный 15-минутный core soak завершён: 8870 событий, integrity/source hashes PASS; residual RSS growth 41.29→57.04 МиБ требует отдельного профилирования. Ни реальная cloud-транскрибация, ни стабильная production RAM не объявлены подтверждёнными.
