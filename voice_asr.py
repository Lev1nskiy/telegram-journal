"""Groq-only async ASR. No translations, URL uploads, paid fallback or private prompts.

2.5.6.1 adds explicit error classification, bounded retries with exponential
backoff and jitter, a circuit breaker, stale-availability diagnostics and
published Free Plan quota caps.  The legacy ``unavailable()`` codes are kept
for backward compatibility; ``availability()`` provides the detailed state.
"""

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import json
import math
import os
import random
import re
import sqlite3
import time
import httpx

ENDPOINT = "https://api.groq.com/openai/v1/audio/transcriptions"
MODELS_ENDPOINT = "https://api.groq.com/openai/v1/models"
MODELS = ("whisper-large-v3-turbo", "whisper-large-v3")
MAX_ATTEMPTS = 3


@dataclass(frozen=True)
class VoiceConfig:
    enabled: bool = False
    provider: str = "groq"
    model: str = MODELS[0]
    language: str = "ru"
    max_duration: int = 300
    max_file_size: int = 20_000_000
    daily_audio_limit: int = 7200
    hourly_audio_limit: int = 1800
    requests_minute: int = 10
    requests_day: int = 100
    concurrent: int = 2
    profile_queue: int = 20
    global_queue: int = 200
    job_ttl: int = 3600
    verified_at: int = 0
    zdr_verified: bool = False
    # Event-driven attestation policy v2: no calendar TTL.  Direct programmatic
    # configs default to the current policy; environment() defaults a missing
    # VOICE_ATTESTATION_POLICY to legacy 0 so old env files require one-time
    # confirmation by the owner through ops/voice_attestation.py.
    attestation_policy: int = 2
    attestation_scope: str = ""

    @classmethod
    def environment(cls):
        from voice_availability import CURRENT_ATTESTATION_POLICY
        names = {
            "max_duration": "VOICE_MAX_DURATION",
            "max_file_size": "VOICE_MAX_FILE_SIZE",
            "daily_audio_limit": "VOICE_DAILY_AUDIO_LIMIT",
            "hourly_audio_limit": "VOICE_HOURLY_AUDIO_LIMIT",
            "requests_minute": "VOICE_REQUESTS_MINUTE",
            "requests_day": "VOICE_REQUESTS_DAY",
            "concurrent": "VOICE_MAX_CONCURRENT_REQUESTS",
            "profile_queue": "VOICE_PROFILE_QUEUE",
            "global_queue": "VOICE_GLOBAL_QUEUE",
            "job_ttl": "VOICE_JOB_TTL",
            "verified_at": "VOICE_FREE_TIER_VERIFIED_AT",
        }
        try:
            vals = {
                k: int(os.environ.get(e, getattr(cls(), k))) for k, e in names.items()
            }
            policy = int(os.environ.get("VOICE_ATTESTATION_POLICY", "0"))
            scope = str(os.environ.get("VOICE_ATTESTATION_SCOPE", ""))[:64]
            # Policy v2 is scope-bound. An env file that claims v2 but has a
            # missing/malformed scope must not become available silently; fall
            # back to legacy policy so the normal one-time review latch fires.
            if policy == CURRENT_ATTESTATION_POLICY and not re.fullmatch(r"[0-9a-f]{32}", scope):
                policy = 0
            vals.update(
                enabled=os.environ.get("VOICE_ENABLED") == "1",
                provider=os.environ.get("VOICE_ASR_PROVIDER", "groq"),
                model=os.environ.get("VOICE_ASR_MODEL", MODELS[0]),
                language=os.environ.get("VOICE_ASR_LANGUAGE", "ru"),
                zdr_verified=os.environ.get("VOICE_ZDR_VERIFIED") == "1",
                attestation_policy=policy,
                attestation_scope=scope,
            )
            c = cls(**vals)
            if not (
                1 <= c.max_duration <= 300
                and 1024 <= c.max_file_size <= 20_000_000
                and 1 <= c.daily_audio_limit <= 144000
                and 1 <= c.hourly_audio_limit <= 36000
                and 1 <= c.requests_minute <= 120
                and 1 <= c.requests_day <= 12000
                and 1 <= c.concurrent <= 2
                and 1 <= c.profile_queue <= 20
                and 1 <= c.global_queue <= 200
                and 60 <= c.job_ttl <= 3600
                and 0 <= c.attestation_policy <= CURRENT_ATTESTATION_POLICY
            ):
                return cls()
            return c
        except (ValueError, TypeError):
            return cls()

    def effective_limit(self, name):
        """Clamp operator values to the published Groq Free Plan caps."""
        from voice_availability import PROVIDER_FREE_LIMITS
        value = int(getattr(self, name))
        cap = PROVIDER_FREE_LIMITS.get(name)
        return min(value, cap) if cap is not None else value

    def effective_limits(self):
        names = ("requests_minute", "requests_day", "hourly_audio_limit", "daily_audio_limit")
        return {name: self.effective_limit(name) for name in names}

    def availability(self, key, now=None):
        from voice_availability import evaluate_voice_availability
        return evaluate_voice_availability(self, key, now)

    def unavailable(self, key, now=None):
        # Backward-compatible machine status; privacy gates are unchanged.
        return self.availability(key, now).legacy_reason


class ASRError(Exception):
    def __init__(self, code, retry=0, *, state=None, retry_after=None, detail=None):
        self.code, self.retry = code, retry
        self.state = state
        self.retry_after = retry_after
        self.detail = detail
        super().__init__(code)


def retry_delay(headers, now=None):
    value = headers.get("retry-after", "60")
    try:
        delay = float(value)
    except (ValueError, TypeError):
        try:
            delay = parsedate_to_datetime(value).timestamp() - (now or time.time())
        except (ValueError, TypeError, OverflowError):
            delay = 60
    return min(86400, max(1, delay)) if math.isfinite(delay) else 60


def backoff_delay(attempt, *, base=2.0, cap=300.0, retry_after=None, jitter=None):
    """Bounded exponential backoff with jitter; honours Retry-After as floor."""
    attempt = max(1, int(attempt))
    delay = min(float(cap), max(0.0, float(base)) * (2 ** min(attempt - 1, 8)))
    floor = 0.0
    if isinstance(retry_after, (int, float)) and not isinstance(retry_after, bool) and math.isfinite(retry_after):
        floor = max(0.0, float(retry_after))
    delay = max(delay, floor)
    if jitter is None:
        jitter = random.uniform(0.0, min(2.0, delay * 0.1 + 0.1))
    return min(86400.0, max(1.0, delay + max(0.0, float(jitter))))


class VoiceCircuitBreaker:
    """Per-runtime breaker for provider 5xx/timeout/network failures."""

    def __init__(self, threshold=3, base_cooldown=30.0, max_cooldown=300.0, clock=None):
        self.threshold = max(1, int(threshold))
        self.base_cooldown = float(base_cooldown)
        self.max_cooldown = float(max_cooldown)
        self.clock = clock or time.time
        self.failures = 0
        self.open_until = 0.0
        self.opened_count = 0
        self.last_failure_at = 0.0
        self.last_success_at = 0.0
        self.half_open = False

    def state(self, now=None):
        now = self.clock() if now is None else float(now)
        if self.open_until <= 0:
            return "CLOSED"
        if now < self.open_until:
            return "OPEN"
        return "HALF_OPEN"

    def allow(self, now=None):
        now = self.clock() if now is None else float(now)
        if self.open_until <= 0:
            return True
        if now < self.open_until:
            return False
        # HALF_OPEN: allow one bounded probe; concurrent callers remain blocked
        # until it finishes.
        if self.half_open:
            return False
        self.half_open = True
        return True

    def record_success(self, now=None):
        now = self.clock() if now is None else float(now)
        self.failures = 0
        self.open_until = 0.0
        self.half_open = False
        self.last_success_at = now

    def record_failure(self, now=None):
        now = self.clock() if now is None else float(now)
        self.failures += 1
        self.last_failure_at = now
        if self.half_open or self.failures >= self.threshold:
            self.opened_count += 1
            cooldown = min(self.max_cooldown, self.base_cooldown * (2 ** min(self.opened_count - 1, 4)))
            self.open_until = now + cooldown
            self.half_open = False
        return self.open_until

    def reset(self):
        self.failures = 0
        self.open_until = 0.0
        self.half_open = False

    def snapshot(self, now=None):
        now = self.clock() if now is None else float(now)
        return {
            "state": self.state(now),
            "failures": self.failures,
            "open_until": self.open_until,
            "cooldown_remaining": max(0.0, round(self.open_until - now, 3)),
            "opened_count": self.opened_count,
            "last_failure_at": self.last_failure_at or None,
            "last_success_at": self.last_success_at or None,
        }


def _classify_429(headers, info, retry_after):
    text = " ".join(str(v) for v in (info or {}).values()).lower()
    if any(token in text for token in (
        "per day", "requests per day", "tokens per day", "rpd", "tpd",
        "daily limit", "daily quota", "quota", "billing", "spend limit",
        "blocked_api_access", "insufficient_quota",
    )):
        return "QUOTA_EXHAUSTED"
    if retry_after >= 3600:
        return "QUOTA_EXHAUSTED"
    return "RATE_LIMITED"


class GroqASRProvider:
    def __init__(self, key, config, transport=None):
        self._key, self.config = key, config
        self.last_rate_limit = {}
        self.client = httpx.AsyncClient(
            timeout=httpx.Timeout(connect=5, read=45, write=30, pool=5),
            trust_env=False,
            follow_redirects=False,
            transport=transport,
        )

    @staticmethod
    def _rate_limit_info(headers):
        """Capture only documented numeric Groq rate-limit headers."""
        result = {}
        for key, header in (
            ("limit_requests", "x-ratelimit-limit-requests"),
            ("remaining_requests", "x-ratelimit-remaining-requests"),
            ("reset_requests", "x-ratelimit-reset-requests"),
        ):
            value = headers.get(header) if headers is not None else None
            if value is None:
                continue
            if key == "reset_requests":
                text = str(value).strip()
                if text and len(text) <= 40:
                    result[key] = text
                continue
            try:
                number = int(str(value).strip())
            except (TypeError, ValueError):
                continue
            if 0 <= number <= 10_000_000:
                result[key] = number
        return result

    async def list_models(self):
        """Supported official GET /openai/v1/models model/permission check."""
        if not isinstance(self._key, str) or not self._key.strip():
            raise ASRError("MISSING_KEY", state="AUTH_FAILED")
        try:
            async with (
                asyncio.timeout(15),
                self.client.stream(
                    "GET", MODELS_ENDPOINT,
                    headers={"Authorization": "Bearer " + self._key},
                ) as r,
            ):
                status = r.status_code
                if status in (401, 403):
                    raise ASRError("CREDENTIALS", state="AUTH_FAILED")
                if status == 429:
                    delay = retry_delay(r.headers)
                    info = await self._error_info(r)
                    state = _classify_429(r.headers, info, delay)
                    raise ASRError("QUOTA", delay, state=state, retry_after=delay)
                if status != 200:
                    raise ASRError("MODELS_UNAVAILABLE", 10, state="PROVIDER_UNAVAILABLE")
                raw = bytearray()
                async for part in r.aiter_bytes(16384):
                    if len(raw) + len(part) > 512_000:
                        raise ASRError("INVALID_RESPONSE", state="PROVIDER_UNAVAILABLE")
                    raw.extend(part)
                value = json.loads(raw)
        except ASRError:
            raise
        except (httpx.TimeoutException, asyncio.TimeoutError):
            raise ASRError("TIMEOUT", 15, state="PROVIDER_UNAVAILABLE") from None
        except httpx.HTTPError:
            raise ASRError("NETWORK", 15, state="PROVIDER_UNAVAILABLE") from None
        except (ValueError, TypeError):
            raise ASRError("INVALID_RESPONSE", state="PROVIDER_UNAVAILABLE") from None
        data = value.get("data") if isinstance(value, dict) else None
        if not isinstance(data, list):
            raise ASRError("INVALID_RESPONSE", state="PROVIDER_UNAVAILABLE")
        ids = []
        for item in data:
            if (isinstance(item, dict) and isinstance(item.get("id"), str)
                    and item.get("active", True) is not False):
                ids.append(item["id"][:100])
        return sorted(set(ids))

    @staticmethod
    async def _error_info(response):
        """Read a bounded, sanitized error classification; never log payloads."""
        info = {}
        try:
            raw = bytearray()
            async for part in response.aiter_bytes(1024):
                if len(raw) + len(part) > 8192:
                    raw.extend(part[: max(0, 8192 - len(raw))])
                    break
                raw.extend(part)
            if not raw:
                return info
            value = json.loads(raw)
            if isinstance(value, dict) and isinstance(value.get("error"), dict):
                error = value["error"]
                for field in ("code", "type", "message"):
                    item = error.get(field)
                    if isinstance(item, (str, int)) and not isinstance(item, bool):
                        info[field] = str(item)[:240]
        except (ValueError, TypeError, httpx.HTTPError):
            return {}
        return info

    async def transcribe(self, audio):
        self.last_rate_limit = {}
        availability = self.config.availability(self._key)
        if not availability.ready:
            raise ASRError(
                availability.legacy_reason or availability.reason,
                state=availability.state,
                detail=availability.reason,
            )
        if not audio or len(audio) > min(self.config.max_file_size, 25 * 1024 * 1024):
            raise ASRError("FILE_SIZE", state="REJECTED")
        try:
            # Filename is constant: no Telegram IDs, message names or file URLs.
            async with (
                asyncio.timeout(60),
                self.client.stream(
                    "POST",
                    ENDPOINT,
                    headers={"Authorization": "Bearer " + self._key},
                    data={
                        "model": self.config.model,
                        "language": "ru",
                        "temperature": "0",
                        "response_format": "verbose_json",
                    },
                    files={"file": ("audio.ogg", audio, "audio/ogg")},
                ) as r,
            ):
                status = r.status_code
                if status in (401, 403):
                    raise ASRError("CREDENTIALS", state="AUTH_FAILED")
                if status == 429:
                    delay = retry_delay(r.headers)
                    info = await self._error_info(r)
                    state = _classify_429(r.headers, info, delay)
                    code = "QUOTA"  # legacy code preserved for existing consumers
                    raise ASRError(code, delay, state=state, retry_after=delay)
                if status == 404:
                    info = await self._error_info(r)
                    raise ASRError("MODEL_UNAVAILABLE", state="MODEL_UNAVAILABLE",
                                   detail="HTTP_404")
                if status >= 500:
                    header_delay = retry_delay(r.headers) if "retry-after" in r.headers else None
                    raise ASRError("TEMPORARY", 10, state="PROVIDER_UNAVAILABLE",
                                   retry_after=header_delay)
                if status == 400:
                    info = await self._error_info(r)
                    text = " ".join(info.values()).lower()
                    if "model" in text and any(token in text for token in (
                        "not found", "does not exist", "unavailable", "decommission", "invalid model",
                    )):
                        raise ASRError("MODEL_UNAVAILABLE", state="MODEL_UNAVAILABLE",
                                       detail="MODEL_REJECTED")
                    raise ASRError("REJECTED", state="REJECTED")
                if status != 200:
                    raise ASRError("REJECTED", state="REJECTED")
                self.last_rate_limit = self._rate_limit_info(r.headers)
                raw = bytearray()
                async for part in r.aiter_bytes(16384):
                    if len(raw) + len(part) > 1_000_000:
                        raise ASRError("INVALID_RESPONSE", state="PROVIDER_UNAVAILABLE")
                    raw.extend(part)
                value = json.loads(raw)
                if not isinstance(value, dict):
                    raise ValueError()
                return value
        except ASRError:
            raise
        except (httpx.TimeoutException, asyncio.TimeoutError):
            raise ASRError("TIMEOUT", 15, state="PROVIDER_UNAVAILABLE") from None
        except httpx.HTTPError:
            raise ASRError("NETWORK", 15, state="PROVIDER_UNAVAILABLE") from None
        except (ValueError, TypeError):
            raise ASRError("INVALID_RESPONSE", state="PROVIDER_UNAVAILABLE") from None

    async def close(self):
        await self.client.aclose()


class FreeTierQuotaManager:
    """Rolling conservative org-wide reservations survive crash and count all attempts."""

    def __init__(self, path, config):
        self.db = sqlite3.connect(path, timeout=5)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript("""CREATE TABLE IF NOT EXISTS vq_reservations(id INTEGER PRIMARY KEY,at REAL NOT NULL,seconds INTEGER NOT NULL);
        CREATE INDEX IF NOT EXISTS vq_time ON vq_reservations(at);
        CREATE TABLE IF NOT EXISTS vq_control(name TEXT PRIMARY KEY,value REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS vq_slots(id BLOB PRIMARY KEY,expires REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS vq_metrics(name TEXT PRIMARY KEY,value REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS vq_meta(name TEXT PRIMARY KEY,value TEXT NOT NULL);""")
        self.config = config

    def metric_add(self, name, amount=1.0):
        with self.db:
            self.db.execute(
                "INSERT INTO vq_metrics VALUES (?,?) ON CONFLICT(name) DO UPDATE SET value=value+excluded.value",
                (str(name)[:80], float(amount)),
            )

    def metric_set_max(self, name, value):
        with self.db:
            self.db.execute(
                "INSERT INTO vq_metrics VALUES (?,?) ON CONFLICT(name) DO UPDATE SET value=MAX(value,excluded.value)",
                (str(name)[:80], float(value)),
            )

    def meta_set(self, name, value):
        with self.db:
            self.db.execute(
                "INSERT INTO vq_meta VALUES (?,?) ON CONFLICT(name) DO UPDATE SET value=excluded.value",
                (str(name)[:80], str(value)[:240]),
            )

    def meta_get(self, name, default=None):
        row = self.db.execute("SELECT value FROM vq_meta WHERE name=?", (str(name)[:80],)).fetchone()
        return row[0] if row else default

    def metrics(self):
        values = {row[0]: row[1] for row in self.db.execute("SELECT name,value FROM vq_metrics")}
        meta = {row[0]: row[1] for row in self.db.execute("SELECT name,value FROM vq_meta")}
        return values, meta

    def reserve(self, duration, now=None):
        now = time.time() if now is None else now
        if (
            not isinstance(duration, (int, float))
            or not math.isfinite(duration)
            or not 0 < duration <= self.config.max_duration
        ):
            return False, now + 86400
        seconds = max(10, math.ceil(duration))
        c = self.config
        self.db.execute("BEGIN IMMEDIATE")
        try:
            last = self.db.execute(
                "SELECT value FROM vq_control WHERE name='clock'"
            ).fetchone()
            now = max(now, last[0] if last else now)
            self.db.execute("REPLACE INTO vq_control VALUES ('clock',?)", (now,))
            self.db.execute("DELETE FROM vq_reservations WHERE at<=?", (now - 86400,))
            block = self.db.execute(
                "SELECT value FROM vq_control WHERE name='block'"
            ).fetchone()
            rows = self.db.execute(
                "SELECT at,seconds FROM vq_reservations ORDER BY at"
            ).fetchall()
            waits = [block[0]] if block and block[0] > now else []
            limits = c.effective_limits()
            for window, limit, audio in (
                (60, limits["requests_minute"], False),
                (86400, limits["requests_day"], False),
                (3600, limits["hourly_audio_limit"], True),
                (86400, limits["daily_audio_limit"], True),
            ):
                active = [r for r in rows if r[0] > now - window]
                used = sum(r[1] if audio else 1 for r in active)
                needed = seconds if audio else 1
                if used + needed > limit:
                    release = used + needed - limit
                    for at, n in active:
                        release -= n if audio else 1
                        if release <= 0:
                            waits.append(at + window + 0.01)
                            break
                    if not active:
                        waits.append(now + window)
            if waits:
                self.db.commit()
                return False, max(waits)
            self.db.execute(
                "INSERT INTO vq_reservations(at,seconds) VALUES (?,?)", (now, seconds)
            )
            self.db.commit()
            return True, now
        except BaseException:
            self.db.rollback()
            raise

    def block(self, until):
        with self.db:
            self.db.execute(
                "INSERT INTO vq_control VALUES ('block',?) ON CONFLICT(name) DO UPDATE SET value=MAX(value,excluded.value)",
                (until,),
            )

    def blocked_until(self, now=None):
        now = time.time() if now is None else now
        row = self.db.execute("SELECT value FROM vq_control WHERE name='block'").fetchone()
        return row[0] if row and row[0] > now else 0.0

    def slot(self, key, expires, now):
        self.db.execute("BEGIN IMMEDIATE")
        with self.db:
            self.db.execute("DELETE FROM vq_slots WHERE expires<=?", (now,))
            if self.db.execute("SELECT 1 FROM vq_slots WHERE id=?", (key,)).fetchone():
                return True
            if (
                self.db.execute("SELECT count(*) FROM vq_slots").fetchone()[0]
                >= self.config.global_queue
            ):
                return False
            self.db.execute(
                "INSERT OR IGNORE INTO vq_slots VALUES (?,?)", (key, expires)
            )
            return True

    def release(self, key):
        with self.db:
            self.db.execute("DELETE FROM vq_slots WHERE id=?", (key,))

    def snapshot(self):
        now = time.time()
        r = self.db.execute(
            "SELECT count(*),coalesce(sum(seconds),0) FROM vq_reservations WHERE at>?",
            (now - 86400,),
        ).fetchone()
        limits = self.config.effective_limits()
        return {
            "reserved_requests_day": r[0],
            "reserved_audio_seconds_day": r[1],
            "remaining_requests_estimate": max(0, limits["requests_day"] - r[0]),
            "remaining_seconds_estimate": max(0, limits["daily_audio_limit"] - r[1]),
            "requests_minute_limit": limits["requests_minute"],
            "requests_day_limit": limits["requests_day"],
            "hourly_audio_limit": limits["hourly_audio_limit"],
            "daily_audio_limit": limits["daily_audio_limit"],
            "blocked_until": self.blocked_until(now),
        }

    def close(self):
        self.db.close()


SERVICE_TRANSCRIPT = re.compile(
    r"^\s*(?:"
    r"продолжение\s+следует|"
    r"спасибо\s+за\s+просмотр(?:!|\.)?|"
    r"субтитры\s+(?:сделал|создавал|подготовил|отредактировал)\b.*|"
    r"редактор\s+субтитров\b.*|"
    r"корректор\s+субтитров\b.*|"
    r"продолжение\s+в\s+следующей\s+серии|"
    r"подписывайтесь\s+на\s+канал\b.*|"
    r"спасибо\s+за\s+внимание\s*[.!]?|"
    r"всем\s+спасибо\s*[.!]?"
    r")\s*[.!?…]*\s*$",
    re.IGNORECASE,
)


def transcript_quality(value, duration):
    """Missing confidence fields are not invented: require confirmation in that case."""
    if not isinstance(value, dict):
        return None, "INVALID_RESPONSE"
    text = value.get("text")
    if not isinstance(text, str) or not text.strip() or len(text) > 6000:
        return None, "EMPTY_OR_LONG"
    text = re.sub(r"\s+", " ", text).strip()
    if SERVICE_TRANSCRIPT.fullmatch(text):
        return None, "SERVICE_TRANSCRIPT"
    letters = re.findall(r"[а-яёa-z]", text.lower())
    if (
        not letters
        or sum(bool(re.match("[а-яё]", c)) for c in letters) / len(letters) < 0.5
    ):
        return None, "NON_RUSSIAN"
    lang = value.get("language", "russian")
    if not isinstance(lang, str):
        return None, "INVALID_LANGUAGE"
    lang = lang.lower()
    if lang not in ("ru", "russian", "русский"):
        return None, "NON_RUSSIAN"
    words = text.lower().split()
    if (
        len(words) > max(15, duration * 5)
        or len(words) >= 12
        and len(set(words)) / len(words) < 0.3
    ):
        return None, "REPETITION_OR_RATE"
    segments = value.get("segments")
    if not isinstance(segments, list) or not segments:
        return text, "NEEDS_CONFIRMATION"
    if len(segments) > 200:
        return None, "INVALID_SEGMENTS"
    known = True
    for s in segments[:200]:
        if not isinstance(s, dict):
            return None, "INVALID_SEGMENTS"
        for field, bound, above in (
            ("no_speech_prob", 0.6, True),
            ("avg_logprob", -1, False),
            ("compression_ratio", 2.4, True),
        ):
            v = s.get(field)
            if v is not None:
                if type(v) not in (int, float) or not math.isfinite(v):
                    return None, "INVALID_QUALITY"
                if v > bound if above else v < bound:
                    return None, "LOW_CONFIDENCE"
            else:
                known = False
        start, end = s.get("start"), s.get("end")
        if (
            start is not None
            and end is not None
            and (
                type(start) not in (int, float)
                or type(end) not in (int, float)
                or not 0 <= start <= end <= duration + 2
            )
        ):
            return None, "ANOMALOUS_SEGMENT"
    return text, "GOOD" if known else "NEEDS_CONFIRMATION"


def ogg_duration(raw):
    """Bounded Ogg/Opus framing inspection, no decoder/model process or disk output."""
    offset = 0
    serial = None
    seq = None
    granule = 0
    skip = 0
    head = False
    ended = False
    while offset < len(raw):
        if (
            offset + 27 > len(raw)
            or raw[offset : offset + 4] != b"OggS"
            or raw[offset + 4] != 0
        ):
            return None
        count = raw[offset + 26]
        end = offset + 27 + count
        if end > len(raw):
            return None
        size = sum(raw[offset + 27 : end])
        body = raw[end : end + size]
        if len(body) != size:
            return None
        ident = int.from_bytes(raw[offset + 14 : offset + 18], "little")
        number = int.from_bytes(raw[offset + 18 : offset + 22], "little")
        if serial is None:
            serial = ident
        if ident != serial or seq is not None and number != seq + 1 or ended:
            return None
        seq = number
        if body.startswith(b"OpusHead"):
            if len(body) < 19 or head:
                return None
            head = True
            skip = int.from_bytes(body[10:12], "little")
        g = int.from_bytes(raw[offset + 6 : offset + 14], "little")
        if g != (1 << 64) - 1:
            granule = max(granule, g)
        ended = bool(raw[offset + 5] & 4)
        offset = end + size
    return (granule - skip) / 48000 if head and ended and granule > skip else None
