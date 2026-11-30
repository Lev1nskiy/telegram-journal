"""Independent bounded async voice lane. No account lock crosses an HTTP await."""

import os
import asyncio
import time
from collections import Counter
from voice_asr import (
    VoiceConfig,
    GroqASRProvider,
    FreeTierQuotaManager,
    ASRError,
    transcript_quality,
)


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
        self.unavailable = None
        self.active_requests = 0

    def ready(self):
        return self.unavailable or self.config.unavailable(self.key)

    def schedule_many(self, owners):
        for owner in sorted(owners, key=lambda o: self.checked.get(o, 0)):
            self.schedule(owner)

    def schedule(self, owner):
        if (
            self.ready()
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

    async def process(self, owner):
        def claim(v):
            self.queue_counts[owner] = dict(
                v.store.db.execute("SELECT state,count(*) FROM jv_jobs GROUP BY state")
            )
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
            if suffix.lower() not in ("ogg", "oga", "opus") or not raw.startswith(
                b"OggS"
            ):
                raise ASRError("UNSUPPORTED_AUDIO")
            from voice_asr import ogg_duration

            duration = ogg_duration(raw)
            if (
                not duration
                or duration > self.config.max_duration
                or abs(duration - data["duration"]) > 2
            ):
                raise ASRError("DURATION_MISMATCH")
            if not await self.work(owner, lambda v: v.valid(key, data, time.time())):
                return
            allowed, due = self.quota.reserve(max(duration, data["duration"]))
            if not allowed:
                data["attempts"] -= 1
                await self.work(owner, lambda v: v.defer(key, data, due))
                self.counts["waiting_for_quota"] += 1
                return
            if self.ready():
                raise ASRError("PREFLIGHT_EXPIRED")
            request_started = time.monotonic()
            self.active_requests += 1
            try:
                response = await self.provider.transcribe(raw)
            finally:
                self.active_requests -= 1
                self.r.metrics.sample(
                    "voice_api_seconds", time.monotonic() - request_started
                )
            del raw
            text, quality = transcript_quality(response, duration)
            if text is None:
                raise ASRError(quality)
            completed = await self.work(
                owner, lambda v: v.complete(key, data, text, quality, time.time())
            )
            self.counts["completed" if completed else "cancelled"] += 1
            self.counts["audio_seconds"] += duration
        except ASRError as e:
            if e.code == "CREDENTIALS":
                self.unavailable = "CREDENTIALS"
            if e.code == "QUOTA":
                self.quota.block(time.time() + e.retry)
            if e.retry and time.time() + e.retry < expires and data["attempts"] < 3:
                await self.work(
                    owner,
                    lambda v, retry=e.retry: v.defer(key, data, time.time() + retry),
                )
            else:
                await self.work(
                    owner, lambda v, code=e.code: v.finish(key, "FAILED", code)
                )
            self.counts["failed_attempts"] += 1
        except Exception:
            # Never log httpx errors, URLs, response bodies, transcript or file identifiers.
            if data["attempts"] < 3 and time.time() + 15 < expires:
                await self.work(owner, lambda v: v.defer(key, data, time.time() + 15))
            else:
                await self.work(
                    owner, lambda v: v.finish(key, "FAILED", "DOWNLOAD_OR_INTERNAL")
                )
            self.counts["failed_attempts"] += 1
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
            active = await self.work(
                owner,
                lambda v: v.store.db.execute(
                    "SELECT 1 FROM jv_jobs WHERE id=? AND state IN ('PENDING','PROCESSING','WAITING_FOR_QUOTA','TRANSCRIBED')",
                    (key,),
                ).fetchone(),
            )
            if not active:
                self.quota.release(key)

    def snapshot(self):
        return {
            "availability": self.ready() or "READY",
            "active_requests": self.active_requests,
            "active_voice_workers": len(self.running),
            "counts": dict(self.counts),
            "queue_size": sum(
                sum(
                    n
                    for state, n in values.items()
                    if state
                    in ("PENDING", "PROCESSING", "WAITING_FOR_QUOTA", "TRANSCRIBED")
                )
                for values in self.queue_counts.values()
            ),
            "quota": self.quota.snapshot(),
            "temporary_disk_bytes": 0,
        }

    async def close(self):
        await self.provider.close()
        self.quota.close()
