"""Independent bounded async voice lane with rich availability and diagnostics.

No account lock crosses an HTTP await. The primary Journal runtime remains
healthy when Voice is degraded; Voice exposes its own subsystem status.
"""

import asyncio
from collections import Counter, deque
from dataclasses import replace
import json
import os
import time

from voice_asr import (
    ASRError,
    FreeTierQuotaManager,
    GroqASRProvider,
    MAX_ATTEMPTS,
    VoiceCircuitBreaker,
    VoiceConfig,
    backoff_delay,
    ogg_duration,
    transcript_quality,
)
from voice_availability import (
    ATTESTATION_REQUIRED,
    AUTH_FAILED,
    AVAILABLE,
    LEGACY_ATTESTATION,
    MODEL_UNAVAILABLE,
    PRIVACY_BLOCKED,
    PROVIDER_FREE_LIMITS,
    PROVIDER_UNAVAILABLE,
    QUOTA_EXHAUSTED,
    RATE_LIMITED,
    READY,
    RECOVERING,
    format_timestamp_utc,
    operator_action,
    operator_explanation,
    public_availability,
)

ACTIVE_STATES = ("PENDING", "PROCESSING", "WAITING_FOR_QUOTA", "TRANSCRIBED")
NOTICE_INTERVAL = 15.0


class VoiceRuntime:
    def __init__(self, runtime, provider=None, config=None):
        self.r = runtime
        self.config = config or VoiceConfig.environment()
        self.key = os.environ.get("GROQ_API_KEY", "")
        self.provider = provider or GroqASRProvider(self.key, self.config)
        self.quota = FreeTierQuotaManager(
            runtime.path.parent / "voice-control.sqlite3", self.config
        )
        self.running = set()
        self.checked = {}
        self.queue_counts = {}
        self.counts = Counter()
        self.unavailable = None  # legacy CREDENTIALS latch kept for compatibility
        self.auth_failed = False
        self.model_unavailable = False
        self.rate_kind = None
        self.active_requests = 0
        self.breaker = VoiceCircuitBreaker()
        self.latency_samples = deque(maxlen=512)
        self.profile_diagnostics = {}
        self.started_at = time.time()
        self.last_success_at = self._meta_float("last_success_at")
        self.last_error_at = self._meta_float("last_error_at")
        self.last_error_code = self.quota.meta_get("last_error_code")
        self.rate_blocked_until = float(self.quota.blocked_until())
        self.last_notice_check = 0.0
        self.provider_review_required = self.quota.meta_get("provider_review_required") == "1"
        try:
            self.provider_review_detected_at = float(self.quota.meta_get("provider_review_detected_at") or 0)
        except (TypeError, ValueError):
            self.provider_review_detected_at = 0.0
        self.provider_review_reason = self.quota.meta_get("provider_review_reason") or ""
        self.observed_rate_limit = {}
        raw_limits = self.quota.meta_get("observed_rate_limit")
        if raw_limits:
            try:
                parsed = json.loads(raw_limits)
                if isinstance(parsed, dict):
                    self.observed_rate_limit = parsed
            except (TypeError, ValueError):
                self.observed_rate_limit = {}
        self._load_persisted_counts()
        self._sync_provider_review()

    def _sync_provider_review(self):
        """Owner re-confirmation after detection clears the event latch."""
        if not self.provider_review_required:
            return
        verified = getattr(self.config, "verified_at", 0)
        if isinstance(verified, (int, float)) and not isinstance(verified, bool) and verified > self.provider_review_detected_at:
            self.provider_review_required = False
            self.provider_review_reason = ""
            self.quota.meta_set("provider_review_required", "0")
            self.quota.meta_set("provider_review_reason", "")

    @staticmethod
    def _clean_rate_limit(rate):
        clean = {}
        if not isinstance(rate, dict):
            return clean
        for key in ("limit_requests", "remaining_requests"):
            value = rate.get(key)
            if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 10_000_000:
                clean[key] = value
        reset = rate.get("reset_requests")
        if isinstance(reset, str) and reset and len(reset) <= 40:
            clean["reset_requests"] = reset
        return clean

    def _observe_provider_limits(self):
        """Detect organization plan/limit changes from documented Groq headers.

        x-ratelimit-limit-requests reports Requests Per Day.  If it exceeds
        the published Free Plan cap, the organization conditions changed:
        fail closed and require explicit owner re-confirmation (no paid use).
        """
        clean = self._clean_rate_limit(getattr(self.provider, "last_rate_limit", None))
        if not clean:
            return False
        self.observed_rate_limit = clean
        try:
            self.quota.meta_set("observed_rate_limit", json.dumps(clean, sort_keys=True))
        except Exception:
            pass
        limit = clean.get("limit_requests")
        if isinstance(limit, int) and limit > PROVIDER_FREE_LIMITS["requests_day"]:
            now = time.time()
            self.provider_review_required = True
            self.provider_review_detected_at = max(self.provider_review_detected_at, now)
            self.provider_review_reason = "PROVIDER_LIMITS_CHANGED"
            self.quota.meta_set("provider_review_required", "1")
            self.quota.meta_set("provider_review_detected_at", str(self.provider_review_detected_at))
            self.quota.meta_set("provider_review_reason", self.provider_review_reason)
            self.quota.meta_set("provider_review_observed_limit", str(limit))
            self._count("provider_review_events")
            return True
        return False

    # -- persistence helpers (no message text, identifiers or secrets) ----
    def _meta_float(self, name):
        value = self.quota.meta_get(name)
        try:
            return float(value) if value is not None else None
        except (TypeError, ValueError):
            return None

    def _count(self, name, amount=1):
        self.counts[name] += amount
        self.quota.metric_add("count_" + str(name), amount)

    def _load_persisted_counts(self):
        try:
            metrics, _meta = self.quota.metrics()
        except Exception:
            return
        for name, value in metrics.items():
            if name.startswith("count_") and isinstance(value, (int, float)):
                self.counts[name[6:]] = int(value)

    def record_owner_state(self, owner, queue, diagnostics):
        """Called from profile maintenance; aggregate only counters, no text."""
        self.queue_counts[owner] = dict(queue or {})
        if isinstance(diagnostics, dict):
            self.profile_diagnostics[owner] = {
                str(k): int(v)
                for k, v in diagnostics.items()
                if isinstance(k, str) and k.startswith("voice_") and isinstance(v, (int, float))
            }

    # -- availability ------------------------------------------------------
    def availability(self, now=None):
        now = time.time() if now is None else float(now)
        base = self.config.availability(self.key, now)
        if not base.ready:
            if base.state in (ATTESTATION_REQUIRED, PRIVACY_BLOCKED):
                self.rate_kind = None
            return base
        self._sync_provider_review()
        if self.auth_failed or self.unavailable == "CREDENTIALS":
            return replace(
                base,
                state=AUTH_FAILED,
                ready=False,
                reason="CREDENTIALS",
                legacy_reason="CREDENTIALS",
                detail="Groq API отклонил ключ авторизации.",
                degraded=True,
                subsystem_status="DEGRADED",
            )
        if self.model_unavailable:
            return replace(
                base,
                state=MODEL_UNAVAILABLE,
                ready=False,
                reason="MODEL_UNAVAILABLE",
                legacy_reason="MODEL_UNAVAILABLE",
                detail="Выбранная модель распознавания недоступна у провайдера.",
                degraded=True,
                subsystem_status="DEGRADED",
            )
        if self.provider_review_required:
            observed = self.observed_rate_limit.get("limit_requests")
            detail = "Провайдер сообщил об изменении условий или лимитов организации"
            if isinstance(observed, int):
                detail += f" (лимит запросов в сутки: {observed}, Free Plan: {PROVIDER_FREE_LIMITS['requests_day']})"
            detail += "; требуется повторное подтверждение владельца."
            return replace(
                base,
                state=ATTESTATION_REQUIRED,
                ready=False,
                reason="PROVIDER_CONDITIONS_REVIEW_REQUIRED",
                legacy_reason=LEGACY_ATTESTATION,
                detail=detail,
                degraded=True,
                subsystem_status="DEGRADED",
            )
        breaker_state = self.breaker.state(now)
        if breaker_state == "OPEN":
            return replace(
                base,
                state=PROVIDER_UNAVAILABLE,
                ready=False,
                reason="CIRCUIT_OPEN",
                legacy_reason="TEMPORARY",
                detail="Провайдер распознавания временно недоступен; действует защитная пауза.",
                degraded=True,
                subsystem_status="DEGRADED",
            )
        if breaker_state == "HALF_OPEN":
            return replace(
                base,
                state=RECOVERING,
                ready=True,
                reason="CIRCUIT_HALF_OPEN",
                legacy_reason=None,
                detail="Голосовой контур восстанавливается после временной ошибки провайдера.",
                degraded=True,
                subsystem_status="RECOVERING",
            )
        blocked = self.rate_blocked_until
        if blocked > now:
            state = self.rate_kind if self.rate_kind in (RATE_LIMITED, QUOTA_EXHAUSTED) else RATE_LIMITED
            return replace(
                base,
                state=state,
                ready=False,
                reason=state,
                legacy_reason="QUOTA",
                detail=(
                    "Исчерпана квота распознавания Groq."
                    if state == QUOTA_EXHAUSTED
                    else "Превышен временный лимит запросов распознавания Groq."
                ),
                degraded=True,
                subsystem_status="DEGRADED",
            )
        return base

    def ready(self):
        av = self.availability()
        if av.ready:
            return None
        return av.legacy_reason or av.reason

    def schedule_many(self, owners):
        for owner in sorted(owners, key=lambda o: self.checked.get(o, 0)):
            self.schedule(owner)

    def schedule(self, owner):
        if (
            not self.availability().ready
            or owner in self.running
            or len(self.running) >= self.config.concurrent
            or self.checked.get(owner, 0) > time.time()
        ):
            return
        if len(self.checked) > 2048:
            self.checked.pop(next(iter(self.checked)))
        self.checked[owner] = time.time() + 0.5
        self.running.add(owner)
        self.r.spawn(self.process(owner), self.running, owner)

    async def work(self, owner, fn):
        async with self.r.owner_locks[owner]:

            def apply(account):
                with account.store.db:
                    return fn(account.store.voice)

            return await self.r.work(owner, apply)

    @staticmethod
    def _job_counts(voice):
        return dict(
            voice.store.db.execute("SELECT state,count(*) FROM jv_jobs GROUP BY state")
        )

    async def process(self, owner):
        def claim(v):
            self.queue_counts[owner] = self._job_counts(v)
            return v.claim(time.time())

        job = await self.work(owner, claim)
        if not job:
            return
        key, data, expires = job
        start = time.monotonic()
        try:
            if not await self.r.refresh_access(
                owner, data["message"]["business_connection_id"], force=True
            ):
                await self.work(owner, lambda v: v.finish(key, "RESTRICTED"))
                return
            if not await self.work(owner, lambda v: v.valid(key, data, time.time())):
                return
            raw, suffix = await asyncio.wait_for(
                self.r.api.fetch(data["file_id"], self.config.max_file_size), timeout=20
            )
            if suffix.lower() not in ("ogg", "oga", "opus") or not raw.startswith(b"OggS"):
                raise ASRError("UNSUPPORTED_AUDIO", state="REJECTED")
            duration = ogg_duration(raw)
            if (
                not duration
                or duration > self.config.max_duration
                or abs(duration - data["duration"]) > 2
            ):
                raise ASRError("DURATION_MISMATCH", state="REJECTED")
            if not await self.work(owner, lambda v: v.valid(key, data, time.time())):
                return
            allowed, due = self.quota.reserve(max(duration, data["duration"]))
            if not allowed:
                data["attempts"] = max(0, data["attempts"] - 1)
                await self.work(owner, lambda v: v.defer(key, data, due))
                self._count("waiting_for_quota")
                return
            av = self.availability()
            if not av.ready:
                raise ASRError(
                    av.legacy_reason or av.reason,
                    state=av.state,
                    detail=av.reason,
                )
            now = time.time()
            if not self.breaker.allow(now):
                data["attempts"] = max(0, data["attempts"] - 1)
                until = max(now + 1, self.breaker.open_until)
                await self.work(owner, lambda v: v.defer(key, data, until))
                self._count("waiting_for_provider")
                return
            request_started = time.monotonic()
            self.active_requests += 1
            try:
                response = await self.provider.transcribe(raw)
            finally:
                self.active_requests -= 1
                self.r.metrics.sample(
                    "voice_api_seconds", time.monotonic() - request_started
                )
            self.breaker.record_success()
            elapsed = time.monotonic() - request_started
            self.latency_samples.append(elapsed)
            self.last_success_at = time.time()
            self.quota.metric_add("latency_count", 1)
            self.quota.metric_add("latency_seconds_total", elapsed)
            self.quota.meta_set("last_success_at", str(self.last_success_at))
            del raw
            self._observe_provider_limits()
            if self.provider_review_required:
                raise ASRError(
                    "PROVIDER_CONDITIONS_REVIEW_REQUIRED",
                    state=ATTESTATION_REQUIRED,
                    detail="PROVIDER_CONDITIONS_REVIEW_REQUIRED",
                )
            text, quality = transcript_quality(response, duration)
            if text is None:
                raise ASRError(quality, state="REJECTED", detail=quality)
            completed = await self.work(
                owner, lambda v: v.complete(key, data, text, quality, time.time())
            )
            self._count("completed" if completed else "cancelled")
            self._count("audio_seconds", int(duration))
        except ASRError as e:
            self._record_error(e)
            now = time.time()
            provider_failure = (
                e.state == PROVIDER_UNAVAILABLE
                or e.code in ("TEMPORARY", "TIMEOUT", "NETWORK", "INVALID_RESPONSE")
            )
            # A half-open probe must always be released. Non-provider outcomes
            # (quota, rejected transcript, credentials, model) mean the endpoint
            # answered, so close the breaker and let the dedicated latch handle
            # the condition; otherwise HALF_OPEN would block voice forever.
            if self.breaker.half_open and not provider_failure:
                self.breaker.record_success(now)
            if e.code == "CREDENTIALS" or e.state == AUTH_FAILED:
                self.unavailable = "CREDENTIALS"
                self.auth_failed = True
                await self.work(
                    owner, lambda v: v.finish(key, "FAILED", "CREDENTIALS")
                )
            elif e.code == "MODEL_UNAVAILABLE" or e.state == MODEL_UNAVAILABLE:
                self.model_unavailable = True
                await self.work(
                    owner, lambda v: v.finish(key, "FAILED", "MODEL_UNAVAILABLE")
                )
            elif e.state == ATTESTATION_REQUIRED or e.code == "PROVIDER_CONDITIONS_REVIEW_REQUIRED":
                await self.work(
                    owner, lambda v, code=e.code: v.finish(key, "FAILED", code)
                )
            elif e.code == "QUOTA":
                self.rate_kind = e.state if e.state in (RATE_LIMITED, QUOTA_EXHAUSTED) else RATE_LIMITED
                self.rate_blocked_until = max(self.rate_blocked_until, now + float(e.retry))
                self.quota.block(self.rate_blocked_until)
                self.quota.meta_set("last_rate_kind", self.rate_kind)
                delay = backoff_delay(
                    data.get("attempts", 1),
                    base=max(1.0, float(e.retry)),
                    cap=86400.0,
                    retry_after=e.retry,
                )
                if e.retry and now + delay < expires and data["attempts"] < MAX_ATTEMPTS:
                    await self.work(
                        owner,
                        lambda v, delay=delay: v.defer(key, data, now + delay),
                    )
                    self._count("retries")
                else:
                    await self.work(
                        owner, lambda v, code=e.code: v.finish(key, "FAILED", code)
                    )
            elif e.state == PROVIDER_UNAVAILABLE or e.code in (
                "TEMPORARY", "TIMEOUT", "NETWORK", "INVALID_RESPONSE"
            ):
                self.breaker.record_failure(now)
                delay = backoff_delay(
                    data.get("attempts", 1),
                    base=max(2.0, float(e.retry or 10)),
                    cap=300.0,
                    retry_after=e.retry_after,
                )
                if (
                    e.retry
                    and now + delay < expires
                    and data["attempts"] < MAX_ATTEMPTS
                ):
                    await self.work(
                        owner,
                        lambda v, delay=delay: v.defer(key, data, now + delay),
                    )
                    self._count("retries")
                else:
                    await self.work(
                        owner, lambda v, code=e.code: v.finish(key, "FAILED", code)
                    )
            else:
                await self.work(
                    owner, lambda v, code=e.code: v.finish(key, "FAILED", code)
                )
            self._count("failed_attempts")
        except Exception:
            # Never log httpx errors, URLs, response bodies, transcript or file identifiers.
            now = time.time()
            if self.breaker.half_open:
                self.breaker.record_failure(now)
            self.last_error_at = now
            self.last_error_code = "DOWNLOAD_OR_INTERNAL"
            self.quota.meta_set("last_error_at", str(now))
            self.quota.meta_set("last_error_code", "DOWNLOAD_OR_INTERNAL")
            self._count("internal_errors")
            if data["attempts"] < MAX_ATTEMPTS and now + 15 < expires:
                delay = backoff_delay(data["attempts"], base=15.0, cap=120.0)
                await self.work(
                    owner,
                    lambda v, delay=delay: v.defer(key, data, now + delay),
                )
                self._count("retries")
            else:
                await self.work(
                    owner, lambda v: v.finish(key, "FAILED", "DOWNLOAD_OR_INTERNAL")
                )
            self._count("failed_attempts")
        finally:
            self.r.metrics.sample("voice_processing_seconds", time.monotonic() - start)
            self.r.metrics.sample(
                "voice_end_to_end_seconds",
                max(0, time.time() - data["message"]["date"]),
            )
            self.r.metrics.sample(
                "voice_queue_wait_seconds",
                max(
                    0,
                    time.time()
                    - data.get("enqueued_at", time.time())
                    - (time.monotonic() - start),
                ),
            )

            def queue_status(v):
                counts = self._job_counts(v)
                active = v.store.db.execute(
                    "SELECT 1 FROM jv_jobs WHERE id=? AND state IN ('PENDING','PROCESSING','WAITING_FOR_QUOTA','TRANSCRIBED')",
                    (key,),
                ).fetchone()
                return counts, bool(active)

            counts, active = await self.work(owner, queue_status)
            self.queue_counts[owner] = counts
            if not active:
                self.quota.release(key)

    def _record_error(self, error):
        now = time.time()
        code = str(getattr(error, "code", "ERROR"))[:40]
        self.last_error_at = now
        self.last_error_code = code
        self.quota.meta_set("last_error_at", str(now))
        self.quota.meta_set("last_error_code", code)
        self._count("errors")
        if getattr(error, "state", None) in (RATE_LIMITED, QUOTA_EXHAUSTED):
            self._count("rate_limits" if error.state == RATE_LIMITED else "quota_exhausted")

    # -- diagnostics and notifications ------------------------------------
    def _latencies(self):
        if not self.latency_samples:
            return {"samples": 0, "mean": None, "p50": None, "p95": None, "p99": None}
        values = sorted(self.latency_samples)
        def pct(p):
            idx = min(len(values) - 1, max(0, int(round((len(values) - 1) * p))))
            return round(values[idx], 4)
        return {
            "samples": len(values),
            "mean": round(sum(values) / len(values), 4),
            "p50": pct(0.50),
            "p95": pct(0.95),
            "p99": pct(0.99),
        }

    def _aggregate_queue(self):
        by_state = Counter()
        for values in self.queue_counts.values():
            for state, count in values.items():
                if state in ACTIVE_STATES:
                    by_state[state] += int(count)
        return sum(by_state.values()), dict(by_state)

    def snapshot(self):
        av = self.availability()
        queue_size, by_state = self._aggregate_queue()
        persisted_metrics, meta = self.quota.metrics()
        quota_snapshot = self.quota.snapshot()
        quota_snapshot["blocked_until"] = max(
            float(quota_snapshot.get("blocked_until") or 0.0),
            float(self.rate_blocked_until or 0.0),
        )
        diagnostics_counts = Counter()
        for values in self.profile_diagnostics.values():
            for key, value in values.items():
                diagnostics_counts[key] += value
        return {
            "availability": av.state,
            "legacy_availability": av.legacy_reason or READY,
            "ready": av.ready,
            "reason": av.reason,
            "detail": av.detail,
            "explanation": operator_explanation(av),
            "action": operator_action(av),
            "provider": av.provider,
            "model": av.model,
            "verified_at": av.verified_at,
            "verified_at_utc": format_timestamp_utc(av.verified_at) if av.verified_at else None,
            "expires_at": av.expires_at,
            "expires_at_utc": format_timestamp_utc(av.expires_at) if av.expires_at else None,
            "remaining_seconds": av.remaining_seconds,
            "remaining_human": "не ограничен",
            "attestation_policy": getattr(self.config, "attestation_policy", 0),
            "scope_bound": bool(getattr(self.config, "attestation_scope", "")),
            "attestation_fresh": av.attestation_fresh,
            "degraded": av.degraded,
            "subsystem_status": av.subsystem_status,
            "worker": {
                "status": "RUNNING" if not self.r.stopping.is_set() else "STOPPING",
                "active_workers": len(self.running),
                "active_requests": self.active_requests,
                "started_at": self.started_at,
            },
            "provider_status": {
                "endpoint": "groq",
                "model": self.config.model,
                "auth_failed": self.auth_failed,
                "model_unavailable": self.model_unavailable,
                "rate_kind": self.rate_kind,
                "circuit_breaker": self.breaker.snapshot(),
                "last_success_at": self.last_success_at,
                "last_error_at": self.last_error_at,
                "last_error_code": self.last_error_code,
                "observed_rate_limit": dict(self.observed_rate_limit),
                "provider_review_required": self.provider_review_required,
                "provider_review_reason": self.provider_review_reason or None,
                "provider_review_detected_at": self.provider_review_detected_at or None,
                "latency_seconds": self._latencies(),
                "persisted_latency_seconds_total": persisted_metrics.get("latency_seconds_total"),
                "persisted_latency_count": persisted_metrics.get("latency_count"),
            },
            "queue_size": queue_size,
            "queue_by_state": by_state,
            "counts": {**dict(self.counts), **{
                key: value for key, value in diagnostics_counts.items()
            }},
            "rejected": {
                key: value
                for key, value in diagnostics_counts.items()
                if key.startswith("voice_rejected")
            },
            "accepted": {
                key: value
                for key, value in diagnostics_counts.items()
                if key.startswith("voice_enqueued")
            },
            "quota": quota_snapshot,
            "temporary_disk_bytes": 0,
            "persisted_metrics": {
                key[len("count_"):]: int(value)
                for key, value in persisted_metrics.items()
                if key.startswith("count_")
            },
            "operator_notices": {
                "last_checked_at": self.last_notice_check or None,
                "only_primary_owner": True,
            },
        }

    def short_status_text(self):
        av = self.availability()
        if av.ready:
            return "Голосовые: доступны."
        return f"Голосовые: временно недоступны ({operator_explanation(av)})"

    def _notice_get(self, *args):
        try:
            return self.r.central.get(*args)
        except Exception:
            return None

    def _notice_put(self, value, *args, expires_at=None):
        try:
            with self.r.db:
                self.r.central.put(value, *args, expires_at=expires_at)
            return True
        except Exception:
            return False

    def _notice_forget(self, *args):
        try:
            with self.r.db:
                self.r.central.forget(*args)
        except Exception:
            pass

    def _send_notice(self, text, icon="warning"):
        control = getattr(self.r, "control", None)
        if control is None or not hasattr(control, "notify_operator"):
            return False
        return bool(control.notify_operator(text, icon=icon))

    def check_notifications(self, now=None):
        """Send deduplicated operator-only notices. Never notifies other users."""
        now = time.time() if now is None else float(now)
        self.last_notice_check = now
        primary = getattr(self.r, "primary_owner", None)
        if not primary:
            return False
        sent_any = False
        av = self.availability(now)
        # Event-driven state notices: missing/legacy policy, changed scope or
        # changed provider conditions.  There are no scheduled TTL reminders.
        if av.state in (ATTESTATION_REQUIRED, PRIVACY_BLOCKED):
            if not self._notice_get("voice_state_notice", primary, av.state, av.reason):
                text = (
                    "<b>Голосовой контур временно недоступен</b>\n"
                    f"Причина: {av.detail}\n"
                    f"Действие: {operator_action(av)}"
                )
                if self._send_notice(text, icon="warning"):
                    self._notice_put(
                        True, "voice_state_notice", primary, av.state, av.reason,
                        expires_at=int(now + 30 * 86400),
                    )
                    sent_any = True
        # Provider failure notices (deduplicated per block window/state).
        if av.state in (RATE_LIMITED, QUOTA_EXHAUSTED):
            bucket = int(max(now + 1, self.rate_blocked_until) // 60)
            if not self._notice_get("voice_provider_notice", primary, av.state, bucket):
                text = (
                    "<b>Достигнут лимит распознавания</b>\n"
                    "Обработка голосовых временно ограничена провайдером. "
                    "Основные функции Telegram Journal продолжают работать."
                )
                if self._send_notice(text, icon="warning"):
                    self._notice_put(
                        True, "voice_provider_notice", primary, av.state, bucket,
                        expires_at=int(now + 3600),
                    )
                    sent_any = True
        elif av.state in (AUTH_FAILED, MODEL_UNAVAILABLE, PROVIDER_UNAVAILABLE):
            if not self._notice_get("voice_provider_notice", primary, av.state):
                if av.state == AUTH_FAILED:
                    text = (
                        "<b>Голосовой контур временно недоступен</b>\n"
                        "Причина: ошибка авторизации Groq API. Проверьте действующий ключ "
                        "в защищённом voice.env; не отправляйте ключ в чат."
                    )
                elif av.state == MODEL_UNAVAILABLE:
                    text = (
                        "<b>Голосовой контур временно недоступен</b>\n"
                        "Причина: выбранная модель распознавания недоступна у провайдера. "
                        "Основные функции Journal продолжают работать."
                    )
                else:
                    text = (
                        "<b>Голосовой контур временно недоступен</b>\n"
                        "Причина: провайдер распознавания временно не отвечает. "
                        "Основные функции Journal продолжают работать."
                    )
                if self._send_notice(text, icon="warning"):
                    self._notice_put(
                        True, "voice_provider_notice", primary, av.state,
                        expires_at=int(now + 3600),
                    )
                    sent_any = True
        # Restoration notice after a blocking state clears (once).
        blocking = av.state in (
            ATTESTATION_REQUIRED, PRIVACY_BLOCKED,
            AUTH_FAILED, MODEL_UNAVAILABLE, PROVIDER_UNAVAILABLE,
        )
        previous = self._notice_get("voice_blocked_state", primary)
        if blocking and previous != av.state:
            self._notice_put(
                av.state, "voice_blocked_state", primary,
                expires_at=int(now + 30 * 86400),
            )
        elif not blocking and previous:
            if self._send_notice(
                "<b>Голосовой контур восстановлен</b>\n"
                "Распознавание голосовых сообщений снова доступно.",
                icon="success",
            ):
                self._notice_forget("voice_blocked_state", primary)
                self._notice_put(av.state, "voice_provider_notice", primary, "restored",
                                 expires_at=int(now + 300))
                sent_any = True
        return sent_any

    async def close(self):
        await self.provider.close()
        self.quota.close()
