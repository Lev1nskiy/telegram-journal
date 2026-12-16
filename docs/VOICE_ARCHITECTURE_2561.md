# Архитектура Voice Recovery 2.5.6.1 RC

Дата: 2026-12-17. Документ описывает голосовой контур после hotfix 2.5.6.1 RC.
Все проверки используют синтетические fixtures; реальные ключи и аудио в
репозиторий и тесты не попадают.

## 1. Компоненты

| Компонент | Файл | Назначение |
|---|---|---|
| Voice Availability Manager | `voice_availability.py` | Единая оценка состояния: конфигурация, privacy-гейты, operator-attestation, runtime-ошибки провайдера; тексты объяснений и действий; публичные лимиты/модели |
| ASR Provider | `voice_asr.py` | `GroqASRProvider`, `VoiceConfig`, `FreeTierQuotaManager`, `VoiceCircuitBreaker`, `backoff_delay`, `transcript_quality` |
| Voice Runtime | `voice_runtime.py` | Ограниченная async-очередь, claim/complete/cancel, диагностика, latency, уведомления оператора |
| Voice Profile | `voice_memory.py` | Персистентные задания `jv_jobs` в зашифрованном профиле, privacy-фильтры, `/voice_status`, dedupe и отмена |
| Runtime/Health | `journal_runtime.py` | Агрегация Voice-очереди и диагностики; `subsystem_status`/`degraded_subsystems` без поломки Health/Recovery Gate |
| Control Plane | `control_plane.py` | `/version`, `/runtime_status`, `notify_operator()` через bounded `jr_control` |
| Attestation CLI | `ops/voice_attestation.py` | Идемпотентные `status`/`confirm`, атомарная запись 0600, sidecar `voice-attestation.json`, ключ не печатается и не изменяется |
| Task reconciliation | `ops/migrate_2561.py` | Аддитивная миграция 2.5.6 + `reconcile_task_state()` без удаления задач |

## 2. Поток обработки голосового

1. Входящее `voice`-сообщение проходит privacy-проверки профиля (доступ к
   диалогу, запрет protected/TTL/forward/paid/ephemeral, авторство, размер,
   длительность, лимит очереди).
2. `VoiceProfile.observe()` определяет доступность по единому
   `availability()`; при отказе увеличивает per-profile счётчик
   `voice_rejected_*`, не сохраняя `file_id`/аудио/текст.
3. Принятое задание сохраняется в `jv_jobs` (`PENDING`), с уникальным
   `file_unique_id`/`action_key` для дедупликации.
4. `VoiceRuntime.schedule_many()` запускает не более `concurrent` (≤2)
   владельцев; HTTP-вызов никогда не выполняется под блокировкой профиля.
5. После скачивания проверяются OGG-подпись, `ogg_duration()`, совпадение
   длительности (±2 c) и `valid()`. Неподходящие данные завершаются `FAILED`
   без создания задач.
6. `FreeTierQuotaManager.reserve()` проверяет минутные/дневные/аудио-лимиты
   (`effective_limits()` зажимает значения до Free caps) и минимальное
   биллинговое окно 10 c. При отказе job получает `WAITING_FOR_QUOTA` и срок
   `due`.
7. `VoiceCircuitBreaker` проверяет cooldown; при открытом breaker job
   откладывается (`WAITING_FOR_QUOTA`/provider wait) без сетевого штурма.
8. `GroqASRProvider.transcribe()` отправляет только аудио и константные
   параметры (`model`, `language=ru`, `response_format=verbose_json`,
   `temperature=0`), без URL-загрузок, подсказок с перепиской/ID и без
   translation.
9. `transcript_quality()` проверяет конечность/диапазоны сегментов,
   длительность, language, отсекает пустой/служебный/галлюцинационный текст.
10. Успешный текст передаётся в общий Reminders pipeline 2.5.6 (тот же, что
    для текста) и создаёт задачи по общим правилам; сырое аудио удаляется из
    памяти, временный диск не используется (`temporary_disk_bytes=0`).
11. `VoiceProfile.cancel()`/`archive_revoke`/privacy-триггеры удаляют задания,
    контекст и освобождают слоты квоты. Устаревший lease не может перезаписать
    новую job.

## 3. Состояния доступности

`AVAILABLE` → голосовые работают; `ATTESTATION_EXPIRING` → работает, но
подтверждение истекает ≤3 суток; `ATTESTATION_EXPIRED`/`ATTESTATION_REQUIRED` →
нужно подтверждение условий; `PRIVACY_BLOCKED` → несовместимая конфигурация
провайдера/языка/ZDR; `AUTH_FAILED` → 401/403; `MODEL_UNAVAILABLE` → 404/модель;
`PROVIDER_UNAVAILABLE` → 5xx/timeout/network, breaker; `RATE_LIMITED` →
временный 429; `QUOTA_EXHAUSTED` → дневная квота/биллинг; `RECOVERING` →
half-open probe; `WORKER_UNHEALTHY` → сбой воркера; `DISABLED` → выключено
оператором.

Legacy-коды `VoiceConfig.unavailable()`/`VoiceRuntime.ready()`
(`DISABLED`, `UNSUPPORTED_CONFIGURATION`, `MISSING_KEY`,
`FREE_TIER_AND_ZDR_CHECK_REQUIRED`, `CREDENTIALS`, `QUOTA`, `TEMPORARY`)
сохранены для обратной совместимости.

## 4. Диагностика и персистентность

- `voice-control.sqlite3` (в каталоге профиля): `vq_reservations`, `vq_control`,
  `vq_slots`, `vq_metrics`, `vq_meta`. Хранятся только числа, состояния и
  временные метки; запрещены `file_id`, текст, ключи, имена и ID чатов.
- Персистентные счётчики: `count_completed`, `count_failed_attempts`,
  `count_retries`, `count_rate_limits`, `count_quota_exhausted`,
  `count_waiting_for_quota`, `count_waiting_for_provider`, `count_errors`,
  `count_internal_errors`, `count_audio_seconds`, `latency_count`,
  `latency_seconds_total`.
- `VoiceRuntime.snapshot()`: `availability`, `legacy_availability`, `ready`,
  `reason`, `detail`, `explanation`, `action`, `provider_status`
  (circuit breaker, last_error/last_success, latency p50/p95/p99),
  `queue_size`/`queue_by_state`, `rejected`, `accepted`, `quota`,
  `operator_notices`. Ключ и тело ответа провайдера никогда не попадают в
  snapshot/логи.
- `/runtime_status` и `Runtime.health()` показывают `subsystem_status.voice`
  и `degraded_subsystems`, не меняя `healthy`, `state`, `readiness`, `reasons`
  основного runtime при деградации только Voice.

## 5. Изоляция и приватность

- Профили изолированы: задания, очередь, квота и счётчики принадлежат владельцу
  профиля; cross-profile mixing запрещён (негативные тесты 34 в
  `AccountIsolation2561Test`).
- `/voice_status` доступен только владельцу профиля; остальные пользователи
  получают отказ/игнорирование.
- Уведомления оператору уходят только primary owner через `control_plane` и
  дедуплицируются в центральном Store; массовые объявления не отправляются.
- `ops/voice_attestation.py` не вызывает Groq, не печатает и не копирует
  `GROQ_API_KEY`; перед записью проверяет права/режим файла (0600), формат
  env, провайдера/модель/language, TTL и точный ключ. Sidecar содержит только
  метаданные подтверждения и ссылки на официальные документы.

## 6. Ограничения

- Локальный Whisper/offline fallback в 2.5.6.1 не подключён; см.
  [VOICE_PROVIDER_POLICY_2561.md](VOICE_PROVIDER_POLICY_2561.md).
- Реальный вызов Groq 2.5.6.1 не выполнялся в автоматических gates; статус
  `NOT_VERIFIED` до отдельного owner-запуска.
- Автоматические тесты не доказывают Free Plan, ZDR или отсутствие payment
  method — это фиксирует только владелец через attestation CLI.
