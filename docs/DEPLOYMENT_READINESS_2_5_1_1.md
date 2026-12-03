> Текущие продуктовые исправления: [PRODUCT_FIXES_QA_2511.md](PRODUCT_FIXES_QA_2511.md). Известные Memory регрессии и структурные ошибки поиска исправлены; semantic quality остаётся NO_GO, production установка не разрешена.

> Актуальное решение владельца: [простой локальный процесс](SIMPLE_RELEASE_PROCESS.md), [ручной деплой без Actions](LOCAL_DEPLOYMENT.md). Обязательные инфраструктурные требования ниже относятся к историческому CI пути; новый LOCAL_VERIFIED использует независимое внешнее одобрение, без GitHub API. Продуктовые quality gates и статус NO_GO сохраняются.

# Допуск 2.5.1.1 RC

**Общий статус: NO_GO для полной интеллектуальной активации и production-рекомендации.** Ветка и Draft PR — результат разработки для ревью. Merge/production этой работой не выполняются.

Завершены code paths и локальные регрессии: negative veto V4, ограниченный context, compact frame, index projection, external CI trust, smoke/progress/status. Итоговые exact-SHA regression, resource/soak и installation reports проверяются отдельно по GitHub Actions.

Незакрытые quality gates: новый frozen natural-language audit V2 precision 0.852/FPR 0.0645; reranker precision/recall targets; полноценная context ablation matrix; независимая семантическая разметка; длительный active-model soak 120 минут; live Telegram/iPhone. Эти статусы не становятся PASS от успешного unittest или JSON=100%.

LLM/reranker selection остаётся null. BASELINE bugfixes и доверенный быстрый установщик имеют отдельные инженерные проверки, но не являются разрешением игнорировать открытые quality gates всего master scope. Производственный CI evidence policy не выдаётся как готовый допуск, пока этот документ NO_GO.


## Собственный CI journal-ci

См. [инструкцию runner](SELF_HOSTED_RUNNER.md), [архитектуру](CI_ARCHITECTURE.md), [безопасность](RUNNER_SECURITY.md) и [диагностику](RUNNER_TROUBLESHOOTING.md). Непривилегированный QA на journal-ci не заменяет LLM isolation и реальный FULL_LOCAL/VERIFIED_FAST install/rollback в одноразовом административном стенде. До новых exact-SHA артефактов текущие проверки NOT_VERIFIED; итоговый продуктовый статус NO_GO сохраняется. Production deployment и merge не выполняются. Существующие команды ручного деплоя применимы только после независимого допуска всех обязательных gates.
