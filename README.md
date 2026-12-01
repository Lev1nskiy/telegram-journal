# Telegram Journal 2.4.7 RC — development snapshot

Current review branch: `release/servercheap-2.4.7`, based on authentic 2.4.6 `996471ed245d709ec61c20b7510de46059fe1c7a`. Readable edit notifications, conversational time/context fixes, bounded fuzzy query correction, persistent admin campaign queue and media download admission guard are implemented. **287 scoped Windows checks PASS** and **28/28 fixed-corpus scenarios** pass. Linux full acceptance, installer/migration/age checks and remaining feature scope are pending. This is a Draft review snapshot, not a production-ready declaration. No server or real recipients were changed.

[Current scope](docs/RELEASE_2_4_7.md) · [QA](docs/QA_2_4_7.md) · [Audit](docs/AUDIT_2_4_7.md) · [Broadcast commands](docs/BROADCAST_MANAGER_V1.md) · [Readiness](docs/DEPLOYMENT_READINESS_2_4_7.md)

Earlier release documentation follows.

# Telegram Journal 2.4.6 RC — Notification UI 2.0 & Task Manager V1

Current candidate: `release/servercheap-2.4.6`, based on published 2.4.5.2 (`636a20cb88a427b392017191150339fd00016f6a`, PR #11). `/settings` chooses detailed (default), inline or compact notifications. `/tasks` opens the native task manager; `/reminders` filters scheduled tasks. Exact diff/history, saved appearance and existing-card actions are implemented. Memory/Voice stay automatic; existing Telegram access, privacy, retention and technical provider gates remain.

[Release](docs/RELEASE_2_4_6.md) · [UI behavior and limits](docs/NOTIFICATION_UI_2.md) · [QA](docs/QA_2_4_6.md) · [Update/rollback](docs/SERVERCHEAP_2_4_6.md). Production VPS was not changed. Client rendering and real Groq ASR remain NOT_TESTED; the owner waived waiting for Live QA.

Earlier release documentation follows.

# Telegram Journal 2.4.5.2 RC — Search & Context Intelligence

Bugfix RC поверх authentic 2.4.5.1 `ebf1f93da7a56225943f50095ae2adcd8c7065e4`. Pragmatics/uncertainty/context, Multitask V3 с независимыми сроками, morphology/fuzzy Deep Search. Memory/Voice остаются постоянными автоматическими функциями без отдельных разрешений. Конкурентное ядро, данные, ключи и команды сохранены. VPS не изменялся, main не объединяется.

[Release](docs/RELEASE_2_4_5_2.md) · [QA](docs/QA_2_4_5_2.md) · [Readiness](docs/DEPLOYMENT_READINESS_2_4_5_2.md) · [Установка](docs/SERVERCHEAP_2_4_5_2.md) · [Откат](docs/ROLLBACK_2_4_5_2.md) · [Multitask](docs/MULTITASK_V3_2_4_5_2.md) · [Поиск](docs/SEARCH_BENCHMARK_2_4_5_2.md).

257 unittest PASS, 16 simulated installer scenarios PASS, synthetic migration/rollback и real age synthetic roundtrip PASS. Frozen first evaluation обнаружила ошибки; postrepair метрики не независимы. Новый полноценный blind/live QA ещё нужен; production GO не выдан. Semantic search не реализован. Подробные ограничения и raw reports приведены выше.

## Сохранённый пользовательский контракт

Ниже — прежнее описание автоматических Memory/Voice и совместимых команд2451; актуальные ограничения2452 определены release/readiness.

## Текстовый Memory

Обычная переписка не должна становиться задачей только из-за повелительного наклонения, «нам», «будем» или «нужно». Общий semantic gate проверяет исполнителя, конкретное действие, неопределённость, бытовое состояние, цитаты/третьих лиц; действует также для контекста и legacy parsing. «Не мог бы ты передать документы?» и «Оплатишь интернет завтра?» от собеседника распознаются как просьбы. Регистр Memory не влияет на решение.

Memory включён постоянно во всех доступных диалогах; переключатели `/memory_on` и `/memory_off` убраны в 2.4.5.1. `/memory_mode` выбирает STRICT/BALANCED/EXTENDED, стандарт после миграции — STRICT. Полезные, но неподтверждённые предложения в STRICT видны в `/tasks` без push-спама. `/reminders` показывает запланированные задачи; время/источник/кнопки и существующий scheduler сохранены. Смена режима не удаляет задачи. «Это не задача» отличается от отмены реального поручения; онлайн-обучения по частной переписке нет.

Несколько самостоятельных поручений поддерживаются консервативным разделением, без переноса одного срока всем действиям. «Пока не решила; отправь договор завтра» сохраняет только самостоятельное поручение. Сложная риторика и произвольная речь не объявляются полностью понятыми.

## Voice

Работает постоянно, отдельного включения не требуется. Предпочтительный провайдер — Groq, `whisper-large-v3-turbo`, `language=ru`, transcriptions без перевода. Нет локального Whisper/PyTorch/CTranslate2, платных fallback, Cloudflare-переключения и внешнего NLP для текста.

Нужен проверенный Free аккаунт без платёжного подключения, включённый ZDR и защищённый `GROQ_API_KEY`. Только локальный счётчик не гарантирует нулевую цену. Проверка организации/аккаунта и реальный ASR в этой среде не выполнены, поэтому cloud WER/CER не заявляются.

`/voice_status` показывает свои задания и причину недоступности провайдера. Голосовые обоих участников доступного диалога обрабатываются без отдельных разрешений: команды `/voice_on`, `/voice_off`, `/voice_allow` и `/voice_revoke` убраны в 2.4.5.1. Передаются только аудиобайты, без истории и Telegram идентификаторов. Защищённые/одноразовые вложения не обрабатываются. Ограничить конкретный чат можно только отзывом доступа бота в Telegram → Автоматизация чатов или `/archive_delete ID_чата`.

Очередь зашифрована, квоты организационные/устойчивые к перезапуску; Ogg передаётся напрямую. Результат идёт в тот же Memory. Исходная дата, автор и голосовой источник сохраняются; обычная речь без задач не создаёт уведомления о транскрибации. Поздние транскрипции используют только ограниченные связанные фрагменты того же диалога.

## Проверка и материалы

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock
.venv/bin/python -m unittest discover -s qa -v
```

Production не требует sklearn/TTS/FFmpeg. Для воспроизведения исследований: `requirements-nlp.lock`; для синтеза тестового аудио отдельно `requirements-audio-fixtures.lock` и ffmpeg. В репозитории есть готовые собственные синтетические Ogg-файлы, реальные пользовательские записи не используются.

[Релиз/ограничения](docs/RELEASE_2_4_5.md) · [Memory Precision](docs/MEMORY_PRECISION_2_4_5.md) · [Voice architecture](docs/VOICE_ARCHITECTURE_2_4_5.md) · [Groq pre-flight](docs/GROQ_PREFLIGHT_2_4_5.md) · [QA/NLP/ASR](docs/QA_EVALUATION_2_4_5.md) · [Производительность](docs/PERFORMANCE_2_4_5.md) · [Установка и откат ServerCheap](docs/SERVERCHEAP_2_4_5.md) · [Живой QA](docs/LIVE_QA_2_4_5.md).

Архивы, версии, обычные медиа, Search/ZIP/CSV, NativeAccess, ключи/профили, durable inbox/курсор, async HTTPX и независимые account workers сохранены. Их автоматическая регрессия не заменяет ещё не проведённый полноценный живой QA поиска/экспорта/долгой эксплуатации. Mini App и HTTP backend не разрабатываются в этом релизе.
