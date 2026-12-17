# Voice Architecture 2.5.7.1 RC

> Дополнение 2.5.7.1: голосовая архитектура и privacy/attestation/breaker не изменялись; reference-transcript QA 200 OGG PASS, реальный ASR/WER/CER — `NOT_VERIFIED` ([VOICE_REFERENCE_QA_REPORT.md](VOICE_REFERENCE_QA_REPORT.md), [VOICE_REAL_ASR_REPORT.md](VOICE_REAL_ASR_REPORT.md)).

> Дополнение 2.5.7 RC: архитектура Voice Recovery сохранена без ослабления privacy/attestation/breaker; 200 синтетических OGG + эталонные расшифровки → durable Voice job → Memory: Precision 1.0/Recall 1.0/parity 200/200 (baseline 0.9371/0.9933/FPR 0.2), реальный Groq ASR/WER/CER — `NOT_VERIFIED`. См. [VOICE_INTELLIGENCE_REPORT.md](VOICE_INTELLIGENCE_REPORT.md), [VOICE_QA_REPORT.md](VOICE_QA_REPORT.md).

# Архитектура Voice Recovery 2.5.6.1 RC

Дата: 2026-12-17. Документ описывает голосовой контур после hotfix 2.5.6.1 RC
(включая событийную политику operator-attestation v2 без календарного TTL).
Все проверки используют синтетические fixtures; реальные ключи и аудио в
репозиторий и тесты не попадают.

## 1. Компоненты

| Компонент | Файл | Назначение |
|---|---|---|
| Voice Availability Manager | `voice_availability.py` | Единая оценка состояния: конфигурация, privacy-гейты, operator-attestation v2, scope/policy, runtime-ошибки; тексты объяснений и действий; публичные лимиты/модели; `attestation_scope()` |
| ASR Provider | `voice_asr.py` | `GroqASRProvider` (transcribe + `list_models()`), `VoiceConfig` (`attestation_policy`, `attestation_scope`), `FreeTierQuotaManager`, `VoiceCircuitBreaker`, `backoff_delay`, `transcript_quality`, захват rate-limit заголовков |
| Voice Runtime | `voice_runtime.py` | Ограниченная async-очередь, claim/complete/cancel, диагностика, latency, event-latch изменения условий провайдера, событийные уведомления оператора |
| Voice Profile | `voice_memory.py` | Персистентные задания `jv_jobs` в зашифрованном профиле, privacy-фильтры, `/voice_status`, dedupe и отмена |
| Runtime/Health | `journal_runtime.py` | Агрегация Voice-очереди и диагностики; `subsystem_status`/`degraded_subsystems` без поломки Health/Recovery Gate |
| Control Plane | `control_plane.py` | `/version`, `/runtime_status`, `notify_operator()` через bounded `jr_control` |
| Attestation CLI | `ops/voice_attestation.py` | Идемпотентные `status`/`confirm`, атомарная запись 0600, policy/scope, sidecar `voice-attestation.json`, ключ не печатается и не изменяется |
| Real provider QA | `ops/voice_real_qa.py` | Owner-run проверка через официальные `GET /openai/v1/models` и один синтетический OGG; только обезличенные агрегаты |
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
   откладывается без сетевого штурма.
8. `GroqASRProvider.transcribe()` отправляет только аудио и константные
   параметры (`model`, `language=ru`, `response_format=verbose_json`,
   `temperature=0`), без URL-загрузок, подсказок с перепиской/ID и без
   translation. Сохраняет только числовые/короткие заголовки
   `x-ratelimit-limit-requests/remaining/reset`.
9. После успешного ответа `VoiceRuntime._observe_provider_limits()` сравнивает
   наблюдаемый RPD-лимит с Free cap (100). Если лимит выше, включается
   fail-closed latch `PROVIDER_CONDITIONS_REVIEW_REQUIRED`: текущий результат не
   превращается в задачу, новые вызовы блокируются до повторного подтверждения
   владельцем; latch хранится в `vq_meta` и переживает перезапуск.
10. `transcript_quality()` проверяет конечность/диапазоны сегментов,
    длительность, language, отсекает пустой/служебный/галлюцинационный текст.
11. Успешный текст передаётся в общий Reminders pipeline 2.5.6 (тот же, что
    для текста) и создаёт задачи по общим правилам; сырое аудио удаляется из
    памяти, временный диск не используется (`temporary_disk_bytes=0`).
12. `VoiceProfile.cancel()`/`archive_revoke`/privacy-триггеры удаляют задания,
    контекст и освобождают слоты квоты. Устаревший lease не может перезаписать
    новую job.

## 3. Состояния доступности и событийная attestation v2

`AVAILABLE` → голосовые работают; `ATTESTATION_REQUIRED` → требуется
однократное/событийное подтверждение владельца (нет подтверждения, legacy
policy, изменилась область настроек, обнаружено изменение условий
провайдера); `PRIVACY_BLOCKED` → несовместимая конфигурация/язык/ZDR или
некорректная/будущая дата; `AUTH_FAILED` → 401/403/MISSING_KEY;
`MODEL_UNAVAILABLE` → 404/неразрешённая модель; `PROVIDER_UNAVAILABLE` →
5xx/timeout/network, breaker; `RATE_LIMITED` → временный 429;
`QUOTA_EXHAUSTED` → дневная квота/биллинг; `RECOVERING` → half-open probe;
`WORKER_UNHEALTHY`; `DISABLED` → выключено оператором.

Календарного `ATTESTATION_EXPIRING/EXPIRED` больше нет; константы оставлены
только для обратной совместимости имён и не выдаются. `verified_at` — дата
подтверждения владельца для аудита. `VOICE_ATTESTATION_POLICY=2` и
`VOICE_ATTESTATION_SCOPE` (SHA-256 от provider/model/language/policy/Free caps)
проверяются в `evaluate_voice_availability()`. Изменение модели/языка/
провайдера/политики/капов даёт `ATTESTATION_SCOPE_CHANGED` или
`ATTESTATION_POLICY_REVIEW_REQUIRED`. Legacy env без policy/scope требует
однократного подтверждения через CLI.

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
  `latency_seconds_total`, `count_provider_review_events`.
- `vq_meta`: `observed_rate_limit` (только числовые заголовки),
  `provider_review_required/reason/detected_at/observed_limit`, last error/success.
- `VoiceRuntime.snapshot()`: `availability`, `legacy_availability`, `ready`,
  `reason`, `detail`, `explanation`, `action`, `provider_status`
  (circuit breaker, last_error/last_success, latency p50/p95/p99,
  `observed_rate_limit`, `provider_review_*`), `queue_size`/`queue_by_state`,
  `rejected`, `accepted`, `quota`, `operator_notices`, `attestation_policy`,
  `scope_bound`. Ключ и тело ответа провайдера никогда не попадают в
  snapshot/логи.
- `/runtime_status` и `Runtime.health()` показывают `subsystem_status.voice`
  и `degraded_subsystems`, не меняя `healthy`, `state`, `readiness`, `reasons`
  основного runtime при деградации только Voice.
- Уведомления оператору только событийные: отсутствие/legacy policy, смена
  scope, provider review latch, ошибки ключа/модели/провайдера, лимиты,
  восстановление после блокировки. Плановых 7д/3д/24ч напоминаний нет.

## 5. Автоматические проверки условий провайдера

- `GroqASRProvider.list_models()` — официальный
  `GET https://api.groq.com/openai/v1/models`; проверяет активные модели,
  доступные ключу/организации; используется в `ops/voice_real_qa.py`.
- Заголовки inference-ответа `x-ratelimit-limit-requests` (RPD),
  `x-ratelimit-remaining-requests`, `x-ratelimit-reset-requests` — читаются и
  сравниваются с Free caps; несовместимый лимит включает review latch.
- Официального API для проверки billing plan / payment method / ZDR / Data
  Controls нет; эти условия подтверждает только владелец через
  `ops/voice_attestation.py confirm` после проверки `console.groq.com`.
  Приложение не использует scraping или неофициальные эндпоинты.

## 6. Изоляция и приватность

- Профили изолированы: задания, очередь, квота и счётчики принадлежат владельцу
  профиля; cross-profile mixing запрещён.
- `/voice_status` доступен только владельцу профиля.
- Уведомления оператору уходят только primary owner через `control_plane` и
  дедуплицируются в центральном Store; массовые объявления не отправляются.
- `ops/voice_attestation.py` не вызывает Groq, не печатает и не копирует
  `GROQ_API_KEY`; пишет 0600 и sidecar без секретов.
- `ops/voice_real_qa.py` запускается владельцем как root, читает root-only
  `voice.env`, не печатает ключ и отправляет только синтетический OGG-fixture.

## 7. Ограничения

- Локальный Whisper/offline fallback в 2.5.6.1 не подключён; см.
  [VOICE_PROVIDER_POLICY_2561.md](VOICE_PROVIDER_POLICY_2561.md).
- Реальный вызов Groq 2.5.6.1 выполняется owner-run скриптом развёртывания/QA;
  статус до выполнения — `NOT_VERIFIED`.
- Автоматические тесты не доказывают Free Plan, ZDR или отсутствие payment
  method — это фиксирует только владелец через attestation CLI.
