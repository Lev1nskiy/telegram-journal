# Правила работы агентов · Telegram Journal

Документ обязателен для всех агентов и людей, работающих с репозиторием.
При конфликте с разовой задачей действует более строгое правило; при
конфликте с прямым решением владельца — решение владельца, зафиксированное
в репозитории или отдельном сообщении.

## 1. Назначение и границы

Telegram Journal — локальный архив сообщений Telegram Business, поиск,
задачи, голосовые сводки, утренний план и Story Insights. Основной runtime —
Python 3.12 на Ubuntu 24.04, systemd-служба `telegram-journal.service`,
каталог приложения `/opt/telegram-journal/app`.

Агент не расширяет функциональный объём, не переписывает архитектуру и не
меняет продуктовую модель без отдельного поручения. Минимальное исправление
предпочтительнее рефакторинга. Любое изменение должно сохранять совместимость
миграций, backup/restore, rollback, Health/Recovery, авторизации и изоляции
профилей.

## 2. Git и ветки

- Основная ветка — `main`. Прямые коммиты, merge и force-push в `main`
  запрещены.
- Историческая ветка Codex `release/servercheap-2.5.5` (PR №26) не
  изменяется без согласования. Текущая ветка OpenCode — `opencode/2.5.7.1`
  (Telegram Journal 2.5.7.1 RC — Search Intelligence & Reliability Hotfix)
  поверх рабочей `2.5.7 RC` (`a805021fcb98281419248769ed8a89caee4761cc`) и
  baseline production `2.5.6.2 RC` (`0774083d7dea492fcc6c256dae2855ca7dc066a4`).
  Не переключайте, не rebase-ьте, не merge-ьте и не force-push-ьте чужую
  ветку без явного согласования.
- Для параллельной работы используйте отдельные worktree. Одна ветка —
  один пишущий агент. Не запускайте одновременно две записи в один worktree.
- Перед изменением проверьте `git status`, `git rev-parse HEAD` и
  `git branch -vv`. Не удаляйте незнакомые незакоммиченные файлы: это может
  быть работа другого агента или владельца.
- Не используйте `git clean -fdx`, `git reset --hard` и массовое удаление
  файлов без подтверждения.
- Коммит должен быть атомарным и содержать только относящиеся к задаче
  файлы. В сообщении коммита указывайте версию, точный SHA основы и
  результат проверок.
- Публикация — обычный push в согласованную ветку. PR остаётся Draft до
  решения владельца. Merge в `main` и production-деплой выполняет только
  владелец или уполномоченный администратор.

## 3. Релизный процесс

Актуальный процесс: [docs/SIMPLE_RELEASE_PROCESS.md](docs/SIMPLE_RELEASE_PROCESS.md).
GitHub хранит исходники и историю; workflows запускаются вручную или на
push в релизную ветку. Отсутствие GitHub Actions не блокирует локальную
сборку, но и не заменяет обязательные проверки.

Обязательные gates для 2.5.7.1 RC (точный финальный SHA):

- `regression` — Linux NATIVE_REGRESSION, 0 fail/errors/skip; Windows даёт только `PORTABLE_FUNCTIONAL`;
- `memory` — `memory_quality_257.py` dev+holdout+mandatory (PASS), `search_benchmark_2571.py` на holdout 1000 (все критерии 2.5.7.1 + A/B/C + ablation), `voice_quality_257.py` (reference Precision ≥95%, Recall ≥90%, parity), архив 63/63; плюс прежние memory-гейты 2.5.6;
- `search` — замороженный holdout 1000 (680 answerable + 320 no-answer): Correct Empty ≥95%, False Result ≤5%, Hit@5 ≥95%, False Empty ≤5%, Returned Precision ≥90%, MRR/nDCG@5 ≥0.95, semantic paraphrase Hit@5 ≥95%, Recall@5 не хуже baseline −2 п.п.;
- `lifecycle` — `qa/run_hosted_release_2571.sh`: оба пути `2.5.6.2→2.5.7.1` и `2.5.7→2.5.7.1`: install, backup, restore, migration ×2, rollback, reinstall;
- `manifest` — `git_blobs`/`git_archive` PASS, детерминированный `source.zip` с ZIP comment = commit;
- `security_gate` — fast/release/deep PASS для 2.5.7.1, 197 новых + 1683 прежних + 16 тестов 2.5.7; `flaky50` — 50/50;
- `performance` — 5..1000 профилей относительно 2.5.7 RC, RAM/CPU/p95/p99 ≤ +10%, soak 120 c PASS;
- `archive_qa` — `qa/archive_reliability_257.py` 63/63 PASS; voice reference PASS, реальный ASR — `NOT_VERIFIED`.

`NOT_VERIFIED` до действий владельца: реальный Groq ASR/WER/CER, production Live QA, 24 ч наблюдения, production root/systemd hardening, Workspace sync; они не подменяются локальными/синтетическими результатами.

Запрещено:

- объявлять проверку PASS, если она не запускалась, была пропущена или
  завершилась ошибкой;
- подменять Live QA синтетическим тестом, а Linux-проверку — Windows-прогоном;
- редактировать отчёты, `evidence.json` или `SHA256SUMS` вручную, чтобы
  «сойтись» с ожидаемым результатом;
- выдавать собственный JSON за независимое одобрение;
- переносить подпись или evidence предыдущего релиза.

## 4. READY_TO_DEPLOY

`READY_TO_DEPLOY` — техническая готовность комплекта, а не разрешение на
деплой. Для 2.5.7.1 RC она требует одновременно:

1. Все обязательные gates имеют `PASS` на точном финальном SHA (CI run/artifact
   IDs привязаны к тому же SHA и сохранены в `evidence.json` комплекта).
2. `source.zip` собран детерминированно из Git blobs точного коммита; ZIP
   comment равен commit; `SHA256SUMS` внутри архива совпадает с manifest.json,
   `reports/` содержит все 36 обязательных отчётов/SBOM с SHA-256.
3. `evidence.json` содержит commit, baseline, checks, deferred, manifest_sha256,
   source_sha256, reports и kit_files; `review.json` фиксирует readiness,
   ограничения, `owner_approval=PENDING`, `deployment=NOT_DEPLOYED`,
   `deployment_verified_created=false`.
4. CI-отчёты (regression/memory/search/lifecycle/performance/flaky50/security gate) и
   локальные Windows/soak доказательства явно разделены; отчёты не подменяют
   Linux CI Windows-прогоном.
5. `verify_kit.py` и `sha256sum --strict -c SHA256SUMS` PASS; staging на VPS
   проверен без изменения production.
6. Владелец отдельно разрешает установку точного SHA (и при необходимости
   staging); агент не может сам подписать решение владельца. До установки
   статусы: `owner_approval=PENDING`, `deployment=NOT_DEPLOYED`; после
   технической установки — `INSTALLED_PENDING_LIVE_QA`, затем Live QA,
   минимум 24 ч наблюдения и подтверждение владельца → `DEPLOYMENT_VERIFIED`.

Агент может подготовить комплект, staging, одну SSH-команду и шаблоны, но не
может сам подписать решение владельца. Если чего-то не хватает, статус —
`NOT_VERIFIED` или `NO_GO`, а не «почти готово».

## 5. Тестирование и доказательства

- Все проверки выполняются на синтетических fixtures. Реальные Telegram-
  аккаунты, Groq-ключи, age-идентичности, базы и переписка в тесты не
  попадают.
- Linux — основной target. Windows-прогон даёт только
  `PORTABLE_FUNCTIONAL`; `fcntl`, systemd, age, права root и `systemctl`
  на Windows не проверяются и остаются `NOT_VERIFIED`.
- Для точного SHA используйте CI-артефакты или явно сохраняйте команды,
  окружение, exit code и хеши отчётов.
- Минимальный набор для релизного кандидата:
  `python tools/release_manifest.py verify --archive --root .`,
  `bash -n ops/install_2571.sh qa/run_hosted_release_2571.sh`, regression,
  memory (`qa/memory_quality_257.py`, `qa/search_benchmark_2571.py`,
  `qa/voice_quality_257.py`), `qa/archive_reliability_257.py`, lifecycle (оба пути),
  security gate 2.5.7.1 fast/release/deep, performance 5..1000, flaky50,
  `python tools/verify_kit_2571.py --kit dist/2.5.7.1`.
- При исправлении дефекта добавьте минимальную регрессию, которая падает
  без исправления. Не увеличивайте тестовый объём искусственно.
- Не повторяйте дорогую проверку, если есть достоверный отчёт на том же
  SHA; проверьте его подлинность и привязку.

## 6. Backup, restore и rollback

- Установщик сначала создаёт и проверяет зашифрованную резервную копию,
  затем останавливает службу. Обход этого порядка запрещён.
- Code rollback возвращает код и конфигурацию, сохраняя текущие базы.
  Полное восстановление старого снимка может потерять сообщения после
  снимка; это отдельная операция, а не обычный откат.
- Не перетирайте новые данные старым снимком. Неоднозначные доставки
  блокируют rollback.
- Сохраняйте `RC255_ROLLBACK_DIR`, журналы и `installed.json` до и после
  операции.
- Перед плановым откатом отзовите сеансы Story Insights в Telegram.
  При аварии завершите их через «Устройства».
- Проверяйте Health/Recovery после установки и после отката: служба
  `active/running`, `NRestarts=0`, health `HEALTHY/READY`, пустые reasons,
  нет ошибок в журнале.

## 7. Секреты и данные

Никогда не выводите, не коммитьте и не пересылайте:

- токены ботов, GitHub, Groq и других API;
- `/etc/telegram-journal/story.json`, `api_hash`, `key`, age-идентичности;
- `*.key`, `*.pem`, `*.session`, `*.sqlite*`, `*.db`, `.env*`,
  резервные копии `*.age`, `*.tar.gz`, архивы сообщений;
- реальные ID пользователей, имена, тексты сообщений, вложения, IP и
  содержимое эксплуатационных журналов.

В публичных документах указывайте только обезличенные идентификаторы и
хеши. Если для диагностики нужен секрет, используйте штатный защищённый
канал, не печатайте значение в терминал и не сохраняйте его в отчёт.

## 8. Story Insights и изоляция профилей

- Используйте только официальный Telegram API и только собственные истории
  авторизованного пользователя.
- Не пытайтесь определять скрытых зрителей, обходить ограничения доступа,
  использовать чужие сессии или публичные пересылки для деанонимизации.
- Недоступная карточка пользователя учитывается только численно; её ID,
  имя и текст не сохраняются.
- Профили изолированы: владелец, ключ, vault, сессии и настройки одного
  профиля не должны быть доступны другому. Отказ при чужом ключе и
  cross-profile mixup — обязательные негативные проверки.
- При отзыве доступа прекращайте обработку и отзывайте временную сессию.
  Не оставляйте сессию после завершения Live QA.

## 9. Мультиагентная работа

- Разделяйте зоны ответственности: один агент — одна ветка/worktree.
  Не пишите в файлы, которые в этот момент меняет другой агент.
- Перед работой прочитайте `AGENTS.md`, `README.md`, релизный документ и
  статус проекта. Не создавайте параллельную документацию с теми же
  фактами.
- Codex и OpenCode не меняют ветки друг друга без согласования. Перенос
  изменений — только через явный diff/PR и решение владельца.
- Если обнаружен блокер другого агента, зафиксируйте его в отчёте, но не
  «исправляйте» чужую ветку молча.
- Workspace синхронизируется только после чтения актуальных документов и
  по фактическим результатам. Не копируйте туда личные архивы, токены,
  IP и сырые журналы.

## 10. Документация и Workspace

- Документация — на русском, если явно не согласован другой язык.
- Обновляйте существующие документы; не создавайте дубликат с теми же
  сведениями. Ссылайтесь на источник вместо копирования длинных таблиц.
- Фиксируйте раздельно: продуктовую готовность, инфраструктурную
  проверку, Live QA, production-состояние и оставшиеся ограничения.
- Если Workspace недоступен, подготовьте изменения локально и укажите,
  что именно не синхронизировано. Не выдавайте локальный черновик за
  обновлённый Workspace.
- Не добавляйте в документацию реальные секреты, ID, IP и содержимое
  сообщений.

## 11. Production и SSH

- Production не изменяется без отдельного поручения владельца. В задачах
  «проверить», «диагностировать», «подготовить» деплой запрещён.
- SSH-диагностика — только чтение: версия, статус службы, журналы,
  каталоги, хеши, свободное место. Не выполнять `systemctl start/stop`,
  `apt`, миграции, запись в `/opt`, `/etc`, `/var/lib`, не менять
  `installed.json` и не запускать установщик.
- Не запрашивайте пароль sudo и не пытайтесь обойти ограничения. Если
  root-файл недоступен, используйте чтение через службу, read-only
  preflight-assertions или зафиксируйте блокер.
- Перед любым production-действием проверьте точный SHA, backup,
  rollback-каталог, health и разрешение владельца.

## 12. Обязательные артефакты релиза

Для каждого кандидата сохраняйте:

- точный commit SHA и baseline;
- `source.zip` с ZIP comment = commit и SHA-256;
- `SHA256SUMS` и manifest SHA-256;
- `evidence.json` с checks, deferred, отчётами и их хешами;
- CI run/job/artifact IDs и точные SHA;
- Story Live результат (агрегаты, без пользовательских данных);
- `review.json` с readiness и статусом одобрения;
- инструкции install и rollback;
- отчёт о том, что production не изменён.

## 13. Definition of Done

Задача считается завершённой, когда:

1. Изменения согласованы с архитектурой и не расширяют объём.
2. Worktree чистый, коммит атомарный, ветка не менялась без согласования.
3. Все обязательные проверки выполнены на точном SHA; пропуски честно
   отмечены `NOT_VERIFIED`.
4. Релизный комплект проверен `verify_kit.py` и `SHA256SUMS`.
5. Инструкции install/rollback актуальны, backup и health проверяемы.
6. Секреты и пользовательские данные не попали в отчёт.
7. Production не изменён, если это не было отдельно поручено.
8. Итоговый статус — `READY_TO_DEPLOY`, `NO_GO` или `BLOCKED` с точной
   причиной и следующим шагом.

## 14. Полезные команды

```bash
# точный SHA и состояние
git rev-parse HEAD
git status --porcelain=v1
git branch -vv

# манифест и архив
python tools/release_manifest.py verify --archive --root .
git archive --format=zip -o source.zip "$(git rev-parse HEAD)"
sha256sum source.zip SHA256SUMS ops/install_255.sh

# проверка комплекта 2.5.5
cd dist/2.5.5
python verify_kit.py
sha256sum --strict -c SHA256SUMS

# Linux-репетиция lifecycle
bash qa/run_hosted_release_255.sh "$(git rev-parse HEAD)" "$PWD/reports" 255

# Story-нагрузка
python qa/load_story_255.py
python qa/story_matrix_255.py
```

## 15. Постоянные требования к автоматизированной сборке и развёртыванию

Эти требования действуют для всех последующих версий (включая hotfix) и не
зависят от наличия GitHub Actions. Полная процедура —
[docs/SIMPLE_RELEASE_PROCESS.md](docs/SIMPLE_RELEASE_PROCESS.md).

1. Все обязательные отчёты создаются на точном чистом SHA коммита
   (`working_tree_dirty=false`, `source_commit == commit`). Правка после отчёта
   требует повторного прогона; отчёты другого SHA не переносятся.
2. Обязательные gates Linux-кандидата: `regression` (нативная, 0
   fail/errors/skip, включая новые группы Voice Recovery и TMSC), `memory` (все
   memory-гейты), `lifecycle` (install/backup/restore/migration/rollback/
   reinstall/Health/Recovery/smoke/signed test receipt), `manifest`
   (`tools/release_manifest.py verify --archive --root .`, `SHA256SUMS` из Git
   blobs, `source.zip` с ZIP comment = commit), kit integrity (`verify_kit.py` и
   `sha256sum --strict -c SHA256SUMS`).
3. Запрещено объявлять PASS для незапущенной/пропущенной/упавшей проверки,
   подменять Linux-прогон Windows-прогоном (`PORTABLE_FUNCTIONAL`), вручную
   править отчёты/`evidence.json`/`SHA256SUMS` и выдавать собственный JSON за
   одобрение владельца.
4. Версия (`bot.VERSION`), `release_notes.json`, `SUPPORTED_VERSIONS` и
   `release_runtime()` в `ops/deployment_receipt_2511.py`,
   `ops/prepare_rollback_2511.py`, `ops/release_files.py`, baseline/hash в
   lifecycle и workflow обновляются согласованно.
5. Развёртывание — только контролируемое и после отдельного разрешения
   владельца на точный SHA: backup (age) и его проверка до остановки службы,
   защищённый root-owned stage, установка с rollback-каталогом, аддитивная
   идемпотентная миграция, systemd drop-in, Health/Recovery, обезличенный отчёт.
   До Live QA и отдельного решения владельца: `INSTALLED_PENDING_LIVE_QA`,
   `installed.json` baseline не перезаписывается, `DEPLOYMENT_VERIFIED` не
   создаётся, массовые объявления не отправляются.
6. `dist/<версия>/` содержит `source.zip`, `SHA256SUMS`, `evidence.json`,
   `review.json`, `verify_kit.py` и отчёты с SHA-256; секреты, реальные данные и
   production-пути в комплект не попадают.
7. `git clean -fdx`, `git reset --hard`, force-push, прямая запись в `main` и
   установка без backup запрещены.

## 16. Постоянные требования к пользовательским анонсам

Полные требования — [docs/AUTOMATIC_ANNOUNCEMENTS.md](docs/AUTOMATIC_ANNOUNCEMENTS.md).

1. Пользовательский анонс пишется простым русским языком: что изменилось, как
   пользоваться, что делать при ограничении. Запрещены SHA, CI/jobs, номера
   тестов, внутренние пути, имена файлов/модулей, `evidence.json`,
   `DEPLOYMENT_VERIFIED` и прочий технический жаргон.
2. Нельзя включать реальные ID, имена, тексты переписки, ключи, токены, IP,
   сырые журналы и персональные данные; допустимы только обезличенные агрегаты.
3. Источник текста — `release_notes.json` строгой структуры
   (`version/title/date/features/changes/fixes/limitations/actions`), без
   внешнего LLM; генератор локальный, детерминированный, с HTML-экранированием
   и контролем лимита Telegram UTF-16.
4. Формулировки должны быть честными: непроверенное (`NOT_VERIFIED`: реальный
   Groq ASR, Live QA, доставка в клиенты) не описывается как проверенное.
5. Автоматическая отправка пользователям — только после подписанного
   `DEPLOYMENT_VERIFIED` и отдельного решения владельца; до Live QA и одобрения
   массовые объявления не отправляются, ручной предпросмотр
   `/announce_update` не утверждает, что установка состоялась.
6. Черновик и итог проверяются `validate_notes`; `release_notes.json`
   синхронизируется с `bot.VERSION` до сборки комплекта. Пример —
   `docs/ANNOUNCEMENT_2561.md`.

## 17. Voice Recovery и Task Manager 2.5.6.1

- Голосовые: единый `voice_availability.py`; состояния, Free caps
  `10/100/1800/7200` с зажимом старых значений `voice.env`; privacy-гейты и
  ZDR не ослаблять; attestation policy v2 событийная (без календарного TTL):
  календарный 7-суточный TTL был внутренним решением 2.4.5 RC, не требованием
  Groq/закона (см. `docs/ATTESTATION_AUDIT_2561.md`), пересмотрен в 2.5.6.1;
  подтверждение владельца бессрочно по календарю, но требует повторной
  проверки при смене policy/scope, при заголовке Groq
  `x-ratelimit-limit-requests` выше Free cap или по решению владельца;
  уведомления только событийные, дедуплицируются и идут только primary owner;
  деградация Voice не ломает основной Health/Recovery и не скрывается (видны
  `subsystem_status.voice`, `degraded_subsystems`, понятный `/voice_status`).
- Attestation обновляется только владельцем через `ops/voice_attestation.py`
  после фактической проверки `console.groq.com` (Free Plan без payment method,
  ZDR включён, лимиты/модель доступны). Успешный ASR не доказывает ZDR/Free.
  Ключ не печатать, не копировать, не коммитить; файл `voice.env` вручную не
  исправлять.
- Task Manager: единый источник `TaskMemoryMixin.is_active_status()`/
  `active_tasks()` для `/tasks`, `/reminders`, bulk, cleanup, reminders, дайджеста
  и `memory_pending`; `active(owner,item)` — только доступ, не статус; старые
  callback-кнопки отвечают «Эта задача больше не активна.» и не меняют
  состояние; ошибка транзакции очистки не показывается как успех.
- `ops/migrate_2561.py` — аддитивная идемпотентная сверка для уже затронутых
  аккаунтов без повторной очистки и удаления задач. Production-дефект
  воспроизводится `TMSC_00` FAIL на `3c16574` и PASS после исправления.
- Обязательные группы Voice QA: Attestation lifecycle ≥30, Availability ≥30,
  Provider errors ≥40, Queue recovery ≥40, Deduplication ≥30, Voice/Text parity
  ≥100, Reminders integration ≥100, Account isolation ≥30, Privacy/security ≥40,
  Operator notifications ≥30, Runtime resilience ≥30, Restart/recovery ≥30;
  TMSC-00..25. Документы: `docs/ATTESTATION_AUDIT_2561.md`,
  `docs/VOICE_ROOT_CAUSE_2561.md`, `docs/VOICE_ARCHITECTURE_2561.md`,
  `docs/VOICE_PROVIDER_POLICY_2561.md`, `docs/VOICE_REAL_PROVIDER_QA_2561.md`,
  `docs/VOICE_RECOVERY_GUIDE.md`, `docs/RELEASE_2561.md`, `docs/QA_2561.md`,
  `docs/LIVE_QA_2561.md`.
- Историческое изменение политики: не возвращать календарный TTL подтверждения
  без нового внешнего/юридического обоснования; не подделывать подтверждения и
  не продлевать их автоматически; `ops/voice_attestation.py` требует явных
  флагов владельца, `ops/voice_real_qa.py` — только синтетический OGG.

## 18. Security Gate и безопасная разработка (2.5.6.1+)

Действует для всех последующих существенных релизов и security-веток.
Подробности: [SECURITY_AUDIT_REPORT.md](docs/SECURITY_AUDIT_REPORT.md),
[SECURITY_FINDINGS.json](docs/SECURITY_FINDINGS.json),
[SECURITY_QA_REPORT.md](docs/SECURITY_QA_REPORT.md).

1. **Security by default**: новая функция не должна ослаблять авторизацию,
   межпрофильную изоляцию, privacy-гейты, шифрование, backup/rollback и
   fail-closed поведение. Нельзя добавлять платные сервисы/подписки/LLM без
   отдельного решения владельца.
2. **Обязательный Security Gate** для существенного релиза/security-ветки:
   `python qa/security_gate_2561.py` PASS; `python -m unittest
   qa.test_security_regression_2561 qa.test_auth_policy_2551
   qa.test_legal_2552 qa.test_story_bridge qa.test_broadcast_admin_248
   qa.test_broadcast_custom_emoji_2552` PASS; полный Linux regression (0
   fail/errors/skip) и lifecycle на точном SHA; manifest/archive; SBOM
   обновлён; pip-audit без известных уязвимостей или с явно оценённым
   ограничением. Windows-прогон остаётся только `PORTABLE_FUNCTIONAL`.
3. **Workflow hardening**: сторонние GitHub Actions закрепляются на 40-hex
   SHA; `permissions` только необходимые (`contents: read` по умолчанию);
   `persist-credentials: false`; `pull_request_target` запрещён; fork PR не
   получает evidence/secrets; release workflows проверяют точный SHA.
4. **Не подделывать и не ослаблять**: нельзя обходить attestation/ZDR/Free
   caps, возвращать календарный TTL подтверждения без внешнего/юридического
   обоснования, печатать/копировать `GROQ_API_KEY`/BOT_TOKEN/секреты,
   отключать privacy-гейты, создавать фиктивные PASS/DEPLOYMENT_VERIFIED
   или принимать `ACCEPTED_RISK` от имени владельца.
5. **Исправления с доказательствами**: для подтверждённого дефекта нужен
   минимальный регрессионный тест (падает без исправления), проверка
   смежных компонентов, запись в `docs/SECURITY_FINDINGS.json` и отчёт об
   исправлении. Не удалять тесты и не подавлять предупреждения сканеров без
   документированного ручного разбора.
6. **Production**: аудит и security-ветка не меняют production, SSH,
   firewall, sudoers, ключи и не запускают destructive-проверки. Любой
   production-деплой/rollback/применение systemd hardening — только после
   отдельного разрешения владельца на точный SHA, backup и проверенного
   rollback-плана. `ops/telegram-journal-hardened.conf` не устанавливается
   автоматически.
7. **Секреты и данные**: в отчёты/коммиты/документацию допускаются только
   обезличенные агрегаты/хеши/коды причин; реальные ID, имена, переписка,
   токены, IP и сырые журналы запрещены. Для инцидентов использовать
   [SECURITY_INCIDENT_RESPONSE.md](docs/SECURITY_INCIDENT_RESPONSE.md).

## 19. Phase II security-hardening и 2.5.6.2 RC

Действует для ветки `opencode/security-hardening-phase2` (PR Draft; merge и
production-деплой — только владелец). Production baseline — `2.5.6.1 RC`
(`aaeae82b03f7459d23830505e24dd7257c3af161`, manifest
`f376390a88ebe07616cdfef410d5ad3f2f493b812990717cbd7f4b2a5d44a3cf`);
Phase I — `d06218ba018ec793213e1df9821548c60222b0e4`.

1. **Security Gate 2.0** обязателен: `python qa/security_gate_2562.py --level
   fast` на каждое изменение; `release`/`deep` — на чистом коммите (deep
   проверяет 19 отчётов `docs/SECURITY_PHASE2_*`, coverage 1622+ сценариев,
   findings register, SBOM `docs/SBOM_2562.cdx.json`, Bandit triage 141/141:
   140 текущих + 1 историческое устранённое B310).
   Workflows: `security-gate-2562.yml`, `rc2562.yml`, `phase2-qa-2562.yml`.
2. **Регрессии**: `python -m unittest qa.test_security_phase2_2562
   qa.test_security_regression_2561`; полный Linux regression/memory/lifecycle
   через `rc2562.yml`; flaky30 (`qa/repeat_flaky_phase2.py`) и performance
   5..1000 (`qa/benchmark_security_phase2.py`) — на точном SHA. Windows —
   только `PORTABLE_FUNCTIONAL`.
3. **Новые инварианты Phase II**: `minimize` до control/owner/lane;
   `valid_update` отклоняет смешанные event envelopes; protected/ephemeral
   control никогда не вызывает fatal; remote LLM — только public DNS с
   pinning, bounded streaming, строгий UDS и consent+key (по умолчанию
   выключен); Voice breaker освобождает half-open probe при non-provider
   исходе; policy v2 без валидного scope fail-closed; broadcast admin
   owner-bound (`owner=0` — только системные); `clear_all_tasks` — все
   active-status задачи владельца в `BEGIN IMMEDIATE`; sync Telegram —
   `hardened_opener()` без proxy/redirect и с лимитом 4 MiB; `nosec` и
   подавления сканеров запрещены.
4. **Attestation policy v2** сохранена: `VOICE_ATTESTATION_POLICY=2`, scope
   binding, без календарного TTL; privacy-гейты не ослаблять; Groq ZDR/Free/
   биллинг подтверждает только владелец.
5. **Установка 2.5.6.2** — только после отдельного разрешения владельца на
   точный SHA: root-owned stage `/opt/telegram-journal-releases/2.5.6.2` из
   проверенного `source.zip`, затем
   `sudo /bin/bash /opt/telegram-journal-releases/2.5.6.2/ops/install_2562.sh
   install` (recipient из `/etc/journal-backup.recipient` или аргументом).
   Скрипт создаёт и проверяет age-backup до остановки службы, запускает
   `migrate_2562.py` дважды, проверяет health/recovery/SQLite/Vault/queues/
   smoke, делает auto-rollback, не перезаписывает `installed.json` и не
   создаёт `DEPLOYMENT_VERIFIED`; статус после установки —
   `INSTALLED_PENDING_LIVE_QA`.
6. **Systemd**: `ops/telegram-journal-hardened.conf` обновлён на
   `MemoryHigh=1024M`, `MemoryMax=1536M` (факт production ~608 MiB RSS /
   ~615 MiB cgroup), `MemorySwapMax=0`, пустой `CapabilityBoundingSet` и др.;
   на production **не применялся**. Применение, 16 pending `noble-updates`,
   обновление `installed.json`/`DEPLOYMENT_VERIFIED` и массовые объявления —
   отдельные решения владельца после Live QA
   (`docs/SECURITY_PHASE2_LIVE_QA.md`).
7. **Артефакты**: 20 файлов Phase II в `docs/` (19 отчётов/планов + SBOM),
   релизный комплект `dist/2.5.6.2/` (`source.zip` с ZIP comment = commit,
   `manifest.json`, `evidence.json`, `review.json`, `SHA256SUMS`,
   `verify_kit.py`, отчёты, `INSTALL.md`, `USER_ANNOUNCEMENT.md`). Комплект
   собирается `tools/build_security_kit_2562.py` только при PASS всех
   обязательных CI checks на точном SHA и проверяется
   `python tools/verify_kit_2562.py --kit dist/2.5.6.2`. `review.json` не
   является разрешением владельца (`owner_approval=PENDING`).
8. **Честные статусы**: нельзя объявлять PASS/READY_TO_DEPLOY без
   доказательств на точном SHA; недоступное (Live QA, Groq ZDR/Free,
   production root-права, systemd hardening, юридические вопросы) остаётся
   `NOT_VERIFIED`; `DEPLOYMENT_VERIFIED` не создаётся; production не
   изменяется без отдельного поручения.

Ссылки: [README](README.md), [Phase II summary](docs/SECURITY_PHASE2_EXECUTIVE_SUMMARY.md),
[Phase II findings](docs/SECURITY_PHASE2_FINDINGS.json),
[Phase II QA](docs/SECURITY_PHASE2_QA_REPORT.md),
[Phase II deployment](docs/SECURITY_PHASE2_DEPLOYMENT_PLAN.md),
[Phase II rollback](docs/SECURITY_PHASE2_ROLLBACK_PLAN.md),
[Phase II owner actions](docs/SECURITY_PHASE2_OWNER_ACTIONS.md),
[Phase II live QA](docs/SECURITY_PHASE2_LIVE_QA.md),
[релиз 2.5.6.1](docs/RELEASE_2561.md),
[Voice Recovery](docs/VOICE_RECOVERY_GUIDE.md),
[Story Insights](docs/STORY_INSIGHTS.md), [нагрузка](docs/STORY_RATE_255.md),
[простой процесс](docs/SIMPLE_RELEASE_PROCESS.md),
[локальный деплой](docs/DEPLOYMENT_GUIDE.md),
[безопасность](SECURITY.md), [данные](PRIVACY.md),
[security-аудит Phase I](docs/SECURITY_AUDIT_REPORT.md).
