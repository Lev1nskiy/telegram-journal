# Telegram Journal · 2.5.6 RC

[Релиз 2.5.6](docs/RELEASE_256.md) · [Ручная установка](docs/DEPLOYMENT_GUIDE.md) · [Откат](docs/ROLLBACK_GUIDE.md) · [QA](docs/QA_256.md) · [Live QA](docs/LIVE_QA_256.md) · [Архитектура Reminders](docs/REMINDERS_ARCHITECTURE_256.md) · [Benchmark](docs/REMINDERS_BENCHMARK_256.md) · [Shadow Report](docs/REMINDERS_SHADOW_REPORT_256.md) · [Юридический отчёт](docs/LEGAL_COMPLIANCE_REPORT.md) · [Story Insights](docs/STORY_INSIGHTS.md)

Reminders Intelligence Overhaul: единый Reminders Engine 2.0 с решениями
`IGNORE/CREATE_TASK/UPDATE_TASK/COMPLETE_TASK/CANCEL_TASK/DEFER_DECISION`,
явный исполнитель `OWNER/COUNTERPART/JOINT/THIRD_PARTY/UNKNOWN`, Temporal
Intelligence 2.0 (диапазоны, условные сроки, `Europe/Moscow` по умолчанию),
Context Engine 2.0, Voice Task Intelligence, read-only LLM-советник со строгим
JSON Schema и безопасным fallback, anti-spam/идемпотентность, компактная
карточка задачи с кнопками `[Выполнено] [Изменить] [Подробнее] [Это не задача]`,
`/tasks` с группировкой/пагинацией/массовыми действиями/помощником очистки,
P0-кнопка «Очистить все задачи» и команда `/tasks_clear`, атомарная очистка с
generation ID/watermark/tombstones, сохранение архива/настроек/Story/согласий
и утреннего приветствия 07:00 МСК. Пользовательские режимы
`strict/balanced/extended` и `/memory_mode` удалены — поведение единообразно.

Ветка: `opencode/2.5.6` от `6bfc861935fdf96cf27e2ce03a4bb41660963674`.
Production не изменялся и остаётся на 2.5.5.2 RC (`77b4933`, `DEPLOYMENT_VERIFIED`
создан ранее). Техническая готовность комплекта 2.5.6 RC — **`READY_TO_DEPLOY`**:
Windows portable regression 770/770 PASS, Linux CI `regression` 804/804 + `memory`
+ `lifecycle` PASS на точном финальном SHA, manifest/archive/kit integrity PASS,
benchmark/независимый корпус/CLEAR-001..030/clear mass/LLM-mock/digest/voice/UX —
PASS. `READY_TO_DEPLOY` — не разрешение на деплой: Live QA владельцем в реальных
клиентах Telegram не выполнялась (`NOT_VERIFIED`), внешний LLM и живой Groq ASR
по умолчанию отключены и не проверялись (`NOT_VERIFIED`), юридические вопросы
открыты. Установка 2.5.6 не выполнялась: `INSTALLED_PENDING_LIVE_QA` не
присваивался, `DEPLOYMENT_VERIFIED` для 2.5.6 не создавался; production не
изменён. Синтетический benchmark 2.5.6 (исходный корпус 4016 labeled):
held-out precision 1.0 (TP 425/FP 0/FN 0/TN 512), recall 1.0,
отложенные поручения 1.0, casual FP 0/412, contrast 1.0, executor 1.0,
temporal 1.0, multi-task F1 1.0, scenarios 500/500, clarifications 200/200,
voice 200/200, anti-spam 100/100 (0 дублей/утечек), cleanup 50/50,
CLEAR-001..030 30/30. Свежий независимый `qa/corpus256_final` (1353 labeled +
suite-файлы, 0 нормализованных дублей и 0 пересечений с исходным/discovery):
precision/recall 1.0, deferred recall 300/300, casual FP 0/533, executor 760/760,
temporal 420/420 + suite 100/100, multi-task F1 1.0, clarifications 60/60,
scenarios 40/40, voice 60/60 parity 1.0, anti-spam 40/40, cleanup 30/30,
leakage 0; baseline 2.5.5.2 на том же корпусе — precision 0.850602 / recall
0.678846 / casual FP 0.116323 / executor 0.656579 / temporal suite 0.79 /
multi-task F1 0.89375. Комплект и точные SHA фиксируются в
`dist/2.5.6/evidence.json` и `review.json`.

[Предыдущая версия 2.5.5.2 RC](docs/RELEASE_2552.md) · [Предыдущая версия 2.5.5.1 RC](docs/RELEASE_2551.md) · [Подключение](docs/START_254.md) · [Нагрузка Story Insights](docs/STORY_RATE_255.md) · [Объявление](docs/STORY_ANNOUNCEMENT.md)

## Предыдущая версия 2.5.2 RC

Telegram Journal хранит доступные сообщения, изменения и вложения из Telegram Business. Он помогает искать записи, выделять задачи из текста и голосовых и экспортировать архив. Выбор собеседника доступен по имени и @тегу.

[Возможности релиза](docs/RELEASE_2_5_2.md) · [Справочник](docs/CONTACT_DIRECTORY.md) · [Интерфейс](docs/IOS_DESIGN_SYSTEM.md) · [QA](docs/QA_2_5_2.md) · [Допуск](docs/DEPLOYMENT_READINESS_2_5_2.md) · [Ручная установка](docs/DEPLOYMENT_2_5_2.md) · [Откат](docs/ROLLBACK_2_5_2.md).

Для самостоятельной установки используется Ubuntu 24.04 и Python 3.12. Служба предназначена для небольшого VPS. Ориентир текущей ресурсной проверки составляет 2 vCPU и около 3,8 ГиБ RAM. Сервер хранит ключи и данные профиля в защищённых каталогах. Фактический Telegram UI и публичность проверяются отдельно.

[Участие](CONTRIBUTING.md) · [Безопасность](SECURITY.md) · [Обработка данных](PRIVACY.md) · [Изменения](CHANGELOG.md) · [План развития](docs/ROADMAP.md).

## Предыдущая версия

Порядок выпуска 2.5.1.1 RC описан в [локальном процессе](docs/SIMPLE_RELEASE_PROCESS.md) и [инструкции ручного деплоя](docs/LOCAL_DEPLOYMENT.md).

# Telegram Journal 2.5.1.1 RC

Memory распознаёт договорённость о совместном действии. Гибридный поиск учитывает тематические признаки, смысл и явную связь ответов. Изменения выпускаются в приватной ветке. [Draft PR №20](https://github.com/Lev1nskiy/telegram-journal/pull/20)

[Релиз](docs/RELEASE_2_5_1_1.md) · [Пользователю](docs/USER_GUIDE_2_5_1_1.md) · [QA](docs/QA_2_5_1_1.md) · [Допуск](docs/DEPLOYMENT_READINESS_2_5_1_1.md) · [Установка](docs/DEPLOYMENT_2_5_1_1.md) · [Статус установки](docs/DEPLOYMENT_DIAGNOSTICS.md) · [Откат](docs/ROLLBACK_2_5_1_1.md).

Локальные продуктовые пороги пройдены. Production-статус определяется после проверки фактически установленной версии, журнала сервиса, бэкапа и пользовательских сценариев. Экспериментальные LLM и cross-encoder остаются выключены.

<details><summary>История прежних версий и исходные справочные материалы</summary>

# Telegram Journal 2.5.0.3 RC

Аварийная стабилизация runtime. [Релиз](docs/RELEASE_2_5_0_3.md), [QA](docs/QA_2_5_0_3.md), [допуск](docs/DEPLOYMENT_READINESS_2_5_0_3.md), [инцидент 2.5.0.2](docs/INCIDENT_ROOT_CAUSE_2_5_0_2.md), [ручная установка](docs/DEPLOYMENT_2_5_0_3.md), [откат](docs/ROLLBACK_2_5_0_3.md).

До завершения CI статус NOT VERIFIED. Production и merge автоматически не выполняются.

# P0: 2.5.0.2 — восстановление ingress и deployment gate

Текущий кандидат release/servercheap-2.5.0.2. Production recovery не подтверждено; следующие продукты приостановлены. Подробности: [аварийный отчёт](docs/EMERGENCY_2_5_0_2.md). Ниже сохранена история прежних кандидатов.

# Telegram Journal 2.5.0.1 RC — аварийное исправление

**P0: production по аварийному ТЗ владельца — неисправная 2.4.8 после отката с установленной 2.5.0.** Подготовлена `release/servercheap-2.5.0.1`, [Draft PR #16](https://github.com/Lev1nskiy/telegram-journal/pull/16). Исправлен воспроизведённый deadlock, подготовлены bounded runtime, durable recovery, Health V2, dual-baseline offline installer и независимые аварийные уведомления. [Релиз](docs/RELEASE_2_5_0_1.md), [RCA](docs/INCIDENT_2_5_0_1.md), [QA](docs/QA_2_5_0_1.md), [готовность](docs/DEPLOYMENT_READINESS_2_5_0_1.md), [установка/откат](docs/SERVERCHEAP_2_5_0_1.md). Merge и production deployment не выполнялись; дальнейшие продуктовые этапы приостановлены.

## Сохранённая история 2.5.0

Telegram Journal сохраняет обычные сообщения, версии и разрешённые вложения из доступных боту диалогов Telegram, сообщает о правках и зарегистрированных удалениях, помогает искать записи и автоматически выделять задачи из текста и голосовых.

Текущая ветка: `release/servercheap-2.5.0`, [Draft PR15](https://github.com/Lev1nskiy/telegram-journal/pull/15) в исправленную 2.4.8 `495ae861b228b8e67467dfb6037b2fac3e10bc11`. Реализованы локальный semantic/hybrid/exact search, encrypted persistent index, bounded background jobs, native UI/filters и Intelligence Core контракты. [Использование](docs/DEEP_SEARCH_V2.md), [релиз](docs/RELEASE_2_5_0.md), [QA](docs/QA_2_5_0.md), [модели](docs/EMBEDDING_MODEL_RESEARCH.md), [ресурсы](docs/SEARCH_BENCHMARK.md), [готовность](docs/DEPLOYMENT_READINESS_2_5_0.md), [установка](docs/SERVERCHEAP_2_5_0.md). Итоговый автоматический статус проверяется по точному head PR; merge/production deployment не выполнялись.

Ниже сохранена история закрытого этапа2.4.8. Основа — подлинная 2.4.7 RC, `c4a34628a839649c887a87fa1be4ea1797fe0125`. По подтверждению владельца в ТЗ 2.4.8 эта версия установлена на VPS.

**2.4.8 RC опубликована в [Draft PR #14](https://github.com/Lev1nskiy/telegram-journal/pull/14); автоматические проверки релиза пройдены.** Реализованы Broadcast Manager V2, аудитория старых профилей без повторного `/start`, панель, pause/resume, контролируемый повтор и объявления после подписанного подтверждения установки. Для `5515378` подтверждены 377/377 тестов кандидата, 311/311 основы, manifest, 17 namespace-сценариев, Linux mock-циклы до 10 000 и настоящий systemd: установка, объявление, откат, повторное обновление, age restore. [Доказательства и границы](docs/QA_2_4_8.md). Production и реальные получатели не менялись; установка требует отдельного поручения владельца.

[Состав 2.4.8](docs/RELEASE_2_4_8.md) · [QA](docs/QA_2_4_8.md) · [Аудит](docs/AUDIT_2_4_8.md) · [Рассылки V2](docs/BROADCAST_MANAGER_V2.md) · [Аудитория V2](docs/AUDIENCE_RESOLUTION_V2.md) · [Автообъявления](docs/AUTOMATIC_ANNOUNCEMENTS.md) · [Готовность](docs/DEPLOYMENT_READINESS_2_4_8.md) · [Установка/откат](docs/SERVERCHEAP_2_4_8.md) · [Roadmap](docs/ROADMAP.md)

## Предыдущая основа 2.4.7

Ниже сохранена история функциональности и первоначальных проверок 2.4.7. Финальный c4a3462 прошёл [push CI](https://github.com/Lev1nskiy/telegram-journal/actions/runs/46760461079) и [PR CI](https://github.com/Lev1nskiy/telegram-journal/actions/runs/46760474267); его рабочая установка позднее подтверждена владельцем в ТЗ 2.4.8. Это не подтверждает проверки нового кода.

- В уведомлениях о редактировании снова отдельно показаны полные версии «Было» и «Стало». Посимвольные отметки и счётчик изменений убраны; история, сворачивание и страницы сохранены.
- Добавлен общий разбор разговорного времени: «полтретьего дня», «без десяти пять вечера», «через полтора часа» и другие проверенные конструкции.
- Исправлены проверенные случаи объединения связанных действий и общей даты для группы поручений. Уточнение срока сохраняет прежний идентификатор задачи и обновляет расписание.
- Поиск учитывает ошибочную раскладку, случайные пробелы и дополнительные опечатки; доступен точный режим.
- Добавлена отдельная устойчивая очередь рассылок для явно назначенных администраторов: черновик, предпросмотр, подтверждение, планирование, отмена и статистика.
- Перед новой загрузкой медиа учитываются общий бюджет, свободное пространство и уже выполняющиеся загрузки. Сохранённые данные ради квоты не удаляются.

После исправления целостности релиза повторно пройдены **288/288 тестов baseline и 311/311 текущей версии** на Ubuntu 24.04/Python 3.12.16. [Linux CI для `a840ce7`](https://github.com/Lev1nskiy/telegram-journal/actions/runs/46758964274) также подтвердил манифест из чистого checkout и `git archive`, три внутренние суммы NLP-моделей, подлинный baseline, пять регрессий генератора, upgrade/rollback/reupgrade, **16/16 сценариев установщика** в rootless namespace Ubuntu 22.04 и настоящее тестовое восстановление age. [Сводка и исходные отчёты](docs/qa-247/hotfix-ci-summary.json). Последующие изменения документации требуют собственной проверки манифеста в CI. На одинаковом наборе из 28 синтетических сценариев исходная версия прошла 20, текущая — 28; ASR подставлен. Реальный systemd, рабочий бэкап и установка на VPS не проверялись.

**Коммит `0f9ceee` использовать для установки нельзя:** его четыре записи SHA256SUMS были рассчитаны по CRLF вместо опубликованных LF. Исправленная сборка считает raw Git blobs; проверки целостности установщика сохранены. Порядок воспроизведения приведён в [руководстве по манифесту](docs/RELEASE_MANIFEST_2_4_7.md).

## Основные команды

| Команда | Назначение |
|---|---|
| `/start` | Начать работу и получить описание обработки данных |
| `/help` | Открыть справку |
| `/version` | Узнать установленную версию |
| `/dialogs` | Посмотреть обнаруженные доступные диалоги |
| `/tasks` | Открыть список задач и действия с ними |
| `/tasks_clear` | Очистить все активные задачи (с подтверждением) |
| `/reminders` | Посмотреть запланированные напоминания |
| `/settings` | Настройки профиля и уведомлений проекта |
| `/search запрос` | Поиск по доступному архиву |
| `/search --exact фраза` | Точный поиск |
| `/search --semantic фраза` | Локальный поиск по смыслу |
| `/search_status` | Состояние индекса и подтверждаемый rebuild |
| `/files` | Каталог сохранённых файлов |
| `/archive_export ID_чата` | Экспорт архива в ZIP |
| `/archive_export_csv ID_чата` | Экспорт в CSV |
| `/voice_status` | Состояние распознавания голосовых |
| `/archive_delete ID_чата` | Удалить сохранённое и прекратить обработку указанного чата |

Административные команды рассылок описаны в [отдельном руководстве](docs/BROADCAST_MANAGER_V1.md). По умолчанию администраторы рассылок не назначены.

## Memory и голосовые

Memory и Voice работают автоматически в доступных диалогах. Отдельные команды включения модулей не нужны. Доступ к чатам настраивается в Telegram → Автоматизация чатов; прежние явные запреты и сроки хранения сохранены. Новые архивы по умолчанию хранятся 30 дней.

Поручения проходят единый Reminders Engine 2.0: структурную проверку намерения, исполнителя `OWNER/COUNTERPART/JOINT/THIRD_PARTY/UNKNOWN`, конкретного действия, времени и контекста. Цитаты, неопределённость, бытовые реплики, немедленные просьбы и сообщения о других людях не превращаются в задачи; сомнительные кандидаты тихие и видны только в `/tasks`. Пользовательские режимы `strict/balanced/extended` и `/memory_mode` удалены — поведение единообразно для всех профилей. Сложная произвольная речь не объявляется полностью распознанной; внешний LLM по умолчанию выключен и требует явного согласия.

Для обычных голосовых используется Groq, `whisper-large-v3-turbo`, `language=ru`. Передаются аудиобайты без истории переписки и Telegram ID. Нужны настроенный `GROQ_API_KEY`, проверенные условия бесплатного аккаунта и сохранённые технические проверки провайдера. Защищённые и одноразовые вложения не обрабатываются. Платного запасного провайдера нет.

## Проверка исходников

На Linux с Python 3.12:

```bash
sha256sum --quiet -c SHA256SUMS
python3.12 tools/release_manifest.py verify --tree HEAD --root . --archive
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock
.venv/bin/python -m unittest discover -s qa -v
```

Рабочий запуск не требует sklearn, локального Whisper, PyTorch, TTS или FFmpeg. Исследовательские зависимости перечислены отдельно в `requirements-nlp.lock`, зависимости синтетических аудиоматериалов — в `requirements-audio-fixtures.lock`. В тестах используются собственные синтетические записи, а не реальные личные сообщения.

## Что ещё не завершено

Локальный semantic/hybrid search и signed automatic announcements реализованы в кандидате; их фактический QA и ограничения описаны выше. Цели Recall@5≥0.85 и дополнительного idle≤350MiB не достигнуты. Внутренний текст PDF/DOCX/OCR, полная интеграция отдельной Event Storage ветки и потоковый экспорт остаются будущими этапами. Реальные Groq ASR, клиенты Telegram, восстановление рабочего бэкапа и длительные проверки этой версии не подтверждены.

Предыдущие версии: [2.4.6](docs/RELEASE_2_4_6.md), [2.4.5.2](docs/RELEASE_2_4_5_2.md), [2.4.5.1](docs/RELEASE_2_4_5_1.md). Их исторические результаты не считаются проверкой 2.4.7.

</details>
