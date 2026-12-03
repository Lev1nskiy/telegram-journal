# Простой процесс разработки и выпуска 2.5.1.1 RC

Решение владельца от 03.12.2026 заменяет обязательную runner/Actions архитектуру. Процесс: разработка → доступные локальные тесты → воспроизводимые benchmarks → проверяемый пакет → публикация исходного SHA в GitHub → ручной допуск владельцем → ручной деплой → health/recovery. Новые VM, сервисы и оркестрация не нужны; GitHub Actions и journal-ci остаются только необязательными инструментами. Все workflows этой ветки переведены на ручной запуск. Платная квота не является условием проверки пакета.

## Реализованный план

1. Автономный qa/local_qa_2511.py: native regression на Linux, явно ограниченная PORTABLE_FUNCTIONAL область на Windows; пропуски и ошибки не превращаются в PASS.
2. qa/local_benchmark_2511.py запускает memory, frozen NLP audit, dataset audit, relevance и language без Actions. Форматы исходных gold/метрики/пороги сохранены. Language local использует закреплённый Windows/Ubuntu backend, один CPU thread и synthetic development corpus; без kernel cgroup это не production-equivalence измерение.
3. tools/local_release_2511.py сверяет Git blobs/manifest/baseline, собирает source.zip непосредственно из exact commit и копирует отчёты с SHA256 в evidence.json. review.json содержит NO_GO при незакрытых gates; сам пакет не выдаёт себе доверие.
4. Независимый ops/verify_local_release.py устанавливается владельцем вне релиза. Внешняя root-owned policy закрепляет exact SHA и SHA256 канонического evidence после проверки владельцем; verifier сверяет архив, ZIP commit comment, все stage files, manifest, hashes и содержание QA. GitHub API и токен не требуются. Политика из самого пакета запрещена.
5. ops/manual_deploy.sh сначала выполняет внешний verifier, затем существующий установщик с --local-evidence. В режиме LOCAL_VERIFIED выполняется deployment smoke; backup, точный baseline, миграция, rollback, health/recovery и receipt сохранены. Автодеплоя, merge и announcements нет.

## Локальные команды

Запускать из корня репозитория в отдельном venv с requirements.lock и requirements-research.lock. OUT — отдельная папка вне checkout. Здесь python означает интерпретатор этого venv.

```text
python qa/local_qa_2511.py --output OUT/regression.json
python qa/local_qa_2511.py --source BASELINE_CHECKOUT --output OUT/baseline.json
python qa/local_benchmark_2511.py --task memory --output OUT/memory-candidate.json
python qa/local_benchmark_2511.py --task memory --source BASELINE_CHECKOUT --output OUT/memory-baseline.json
python qa/local_benchmark_2511.py --task nlp-audit --output OUT/nlp-quality.json
python qa/local_benchmark_2511.py --task dataset --output OUT/dataset.json
python qa/local_benchmark_2511.py --task relevance --work MODEL_WORK --output OUT/deep-search.json
python qa/local_benchmark_2511.py --task language --model qwen35-08-q4 --work LLM_WORK --output OUT/language.json --samples 24 --contexts 1024 --variants compact_frame
python tools/local_release_2511.py --reports OUT --output REVIEW_PACKAGE
```

BASELINE_CHECKOUT — отдельный checkout 8e2b0a05ad1534a458f28e1da5236ced8a5c69fd. Перед тестами изменения должны быть закоммичены; пакет отвергает грязный checkout и отчёт другого SHA. Команда frozen audit может завершиться успешно как программа, но quality_gate=NO_GO сохраняет запрет выпуска. Не использовать этот frozen набор для настройки модели.

## Что является допуском

Реальные критерии: целостность/точный SHA, успешная регрессия в заявленной области, совместимость memory/baseline, прежние пороги качества NLP и Deep Search, безопасные backup/migration/rollback и health при ручной установке. Значок Actions, название runner, новая VM или наличие внешнего сервиса сами по себе не являются критериями продукта. Удаление зависимости от CI не отменяет NO_GO по качеству.

На Windows недоступны настоящий Linux ownership, systemd и kernel cgroup. Эти проверки обозначаются NOT_VERIFIED. LLM по умолчанию не выбран и не устанавливается; его включение требует отдельного качества и изоляции. Для дополнительного Linux QA можно вручную использовать уже существующий journal-ci через обычную сессию без sudo либо существующий Linux development host. Привилегированные разрушительные install/rollback rehearsal допустимы только в уже имеющемся отдельном непроизводственном окружении; если его нет, сохраняется NOT_VERIFIED. Новую VM не требуем, production не используем как испытательный полигон.

## Текущее состояние

575/575 regression на journal-ci подтверждены для предыдущего 960800c43269ae4f35e08dec9b29714fe5d710b2, run 47137062427; baseline 515 тестов. Это историческое дополнительное свидетельство, не доказательство финального SHA после упрощения. Повторный preflight run 47136179484 подтвердил cpu.max 200000 100000, memory.max 3984588800, memory.swap.max 0. Новый resource/30-min soak после этого не запускался. Итоговый статус 2.5.1.1 остаётся NO_GO: frozen NLP audit и качество поиска ранее не прошли; автоматического допуска нет.
