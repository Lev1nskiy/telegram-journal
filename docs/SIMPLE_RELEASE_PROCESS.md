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

## Постоянные требования к автоматизированной сборке и развёртыванию (2.5.6.1+)

Эти требования действуют для каждого релиза/хотфикса и не отменяются отсутствием
GitHub Actions:

1. **Чистый точный SHA.** Все обязательные отчёты (regression, memory,
   lifecycle, manifest, kit) создаются на точном чистом коммите
   (`working_tree_dirty=false`, `source_commit == commit`). Правка кода после
   отчёта требует нового прогона; отчёт предыдущего SHA не переносится.
2. **Обязательные gates.** Для Linux-кандидата: `regression` (нативная
   регрессия, 0 fail/errors/skip, все новые группы Voice Recovery/TMSC включены),
   `memory` (все memory-гейты и synthetic QA), `lifecycle` (install, backup,
   restore, additive migration, rollback, reinstall, Health/Recovery,
   `deployment_smoke`, signed test receipt в изолированном стенде),
   `manifest` (`tools/release_manifest.py verify --archive --root .`, SHA256SUMS
   из Git blobs, `source.zip` с ZIP comment = commit), kit integrity
   (`verify_kit.py` + `sha256sum --strict -c SHA256SUMS`).
3. **Пороги и честность.** Нельзя объявлять PASS для незапущенной, пропущенной
   или упавшей проверки; Windows-прогон — только `PORTABLE_FUNCTIONAL`, Linux
   systemd/root/ownership и реальный провайдер остаются `NOT_VERIFIED` без
   фактического запуска. Нельзя вручную редактировать отчёты/evidence/SHA256SUMS
   под ожидаемый результат.
4. **Версии и совместимость.** `bot.VERSION`, `release_notes.json`,
   `ops/deployment_receipt_2511.SUPPORTED_VERSIONS`, `release_runtime()`,
   `ops/prepare_rollback_2511`, `ops/release_files.py` (обязательный состав
   файлов), lifecycle baseline/hash и workflow версии обновляются согласованно
   в одном коммите.
5. **Развёртывание.** Только контролируемое, после отдельного разрешения
   владельца на точный SHA: сначала backup (age) и его проверка, затем
   остановка службы, установка из защищённого root-owned stage, аддитивная
   идемпотентная миграция, systemd drop-in, Health/Recovery и отчёт. До Live QA
   и отдельного решения владельца сохраняется `INSTALLED_PENDING_LIVE_QA`;
   `installed.json` baseline не перезаписывается, `DEPLOYMENT_VERIFIED` не
   создаётся, массовые объявления не отправляются. `git clean -fdx`,
   `git reset --hard`, force-push и установка без backup запрещены.
6. **Сборка комплекта.** `dist/<версия>/` содержит `source.zip`, `SHA256SUMS`,
   `evidence.json` (commit/baseline/hashes/checks/reports), `review.json`
   (readiness/ограничения/статус одобрения), `verify_kit.py` и отчёты с
   SHA-256. Скрипты сборки не подменяют результаты и запускаются на чистом SHA;
   секреты, реальные данные и production-пути в комплект не попадают.
7. **Пользовательские анонсы.** Только простой русский текст без SHA/CI/тестов/
   техножаргона, на основе `release_notes.json`, с честными ограничениями;
   автоматическая отправка — только после подписанного `DEPLOYMENT_VERIFIED` и
   отдельного решения владельца. Подробнее — в
   [AUTOMATIC_ANNOUNCEMENTS.md](AUTOMATIC_ANNOUNCEMENTS.md) и `AGENTS.md`.

## Текущее состояние

575/575 regression на journal-ci подтверждены для предыдущего 960800c43269ae4f35e08dec9b29714fe5d710b2, run 47137062427; baseline 515 тестов. Это историческое дополнительное свидетельство, не доказательство финального SHA после упрощения. Повторный preflight run 47136179484 подтвердил cpu.max 200000 100000, memory.max 3984588800, memory.swap.max 0. Новый resource/30-min soak после этого не запускался. Итоговый статус 2.5.1.1 остаётся NO_GO: frozen NLP audit и качество поиска ранее не прошли; автоматического допуска нет.
