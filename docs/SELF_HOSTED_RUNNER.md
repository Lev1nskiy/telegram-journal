# Необязательный runner

Решение владельца от 03.12.2026: runner не является обязательной частью выпуска; приоритет SIMPLE_RELEASE_PROCESS.md и LOCAL_DEPLOYMENT.md. Дополнительные VM и административные runner не разворачиваются. Ниже справка для ручного использования существующего journal-ci.

# Собственный runner 2.5.1.1 RC

Постоянный journal-ci: Ubuntu 24.04.5, 6 vCPU, фиксированные 6 ГБ RAM; по подтверждению владельца внутри VM доступны 5,3 ГиБ. Runner id 21, пользователь journalrunner, без sudo. Это инженерный стенд, отдельный от production.

Ручной Runner Preflight проверяет фактическую MemAvailable, диск, системные зависимости, сеть и kernel cgroup. Для тяжёлых этапов требуется минимум 4300 МиБ свободной RAM и 5 ГБ диска. Максимальная настройка Hyper-V не заменяет измерение /proc/meminfo.

Ручной Journal self-hosted engineering QA выполняется только владельцем репозитория либо JOURNAL_CI_OPERATOR, на release/servercheap-2.5.1.1. Этапы: regression, relevance, resource, language. Общая concurrency journal-ci-exclusive и flock запрещают параллельную нагрузку. Автоматические push/PR triggers удалены; workflow запускается только вручную.

В regression: baseline 8e2b0a05ad1534a458f28e1da5236ced8a5c69fd, полный candidate unittest, manifest, memory и независимый замороженный аудит. В resource: cgroup enforcement probe, concurrency, matrix 1/5/10/25/50, 1800 секунд mixed soak. В language: 24 development примера, compact_frame, контекст 1024; это исследование, а не допуск модели. Relevance повторяет существующие критерии без настройки на holdout.

Все тяжёлые процессы и их дочерние процессы наследуют общий CPUQuota=200%, MemoryMax=3800M, MemorySwapMax=0. Language server запускается дочерним процессом в этом же cgroup. Его профиль на self-hosted отличается от прежнего отдельного модельного лимита 100%/1792M; метрики нельзя выдавать за тот же эксперимент. Resource report сохраняет реальные cpu.max, memory.max, memory.swap.max, memory.peak, memory.events и CPU throttling.

Свежий venv на каждый job; pip cache и модели находятся в ~/.cache/telegram-journal-ci. Модели адресуются SHA256 и проверяются при каждом обращении. Неизменившийся валидный файл повторно из сети не скачивается; рабочая копия отдельная. Лимит model cache 16 ГБ, резерв диска 2 ГБ плюс размер загрузки. Удалять cache разрешено владельцу только при свободном runner, без удаления actions-runner или общих системных каталогов.

Артефакты journal-ci-STAGE содержат исходный SHA и run id. execution.json обозначает только PASS_NONPRIVILEGED, privileged_gates=NOT_RUN. Готовность релиза устанавливается отдельно. Merge и production deployment отсутствуют.
