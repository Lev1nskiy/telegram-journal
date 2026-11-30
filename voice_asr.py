"""Groq-only async ASR. No translations, URL uploads, paid fallback or private prompts."""

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import math
import os
import re
import sqlite3
import time
import httpx

ENDPOINT = "https://api.groq.com/openai/v1/audio/transcriptions"
MODELS = ("whisper-large-v3-turbo", "whisper-large-v3")


@dataclass(frozen=True)
class VoiceConfig:
    enabled: bool = False
    provider: str = "groq"
    model: str = MODELS[0]
    language: str = "ru"
    max_duration: int = 300
    max_file_size: int = 20_000_000
    daily_audio_limit: int = 25920
    hourly_audio_limit: int = 6480
    requests_minute: int = 18
    requests_day: int = 1800
    concurrent: int = 2
    profile_queue: int = 20
    global_queue: int = 200
    job_ttl: int = 3600
    verified_at: int = 0
    zdr_verified: bool = False

    @classmethod
    def environment(cls):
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
            vals.update(
                enabled=os.environ.get("VOICE_ENABLED") == "1",
                provider=os.environ.get("VOICE_ASR_PROVIDER", "groq"),
                model=os.environ.get("VOICE_ASR_MODEL", MODELS[0]),
                language=os.environ.get("VOICE_ASR_LANGUAGE", "ru"),
                zdr_verified=os.environ.get("VOICE_ZDR_VERIFIED") == "1",
            )
            c = cls(**vals)
            if not (
                1 <= c.max_duration <= 300
                and 1024 <= c.max_file_size <= 20_000_000
                and 1 <= c.daily_audio_limit <= 25920
                and 1 <= c.hourly_audio_limit <= 6480
                and 1 <= c.requests_minute <= 18
                and 1 <= c.requests_day <= 1800
                and 1 <= c.concurrent <= 2
                and 1 <= c.profile_queue <= 20
                and 1 <= c.global_queue <= 200
                and 60 <= c.job_ttl <= 3600
            ):
                return cls()
            return c
        except (ValueError, TypeError):
            return cls()

    def unavailable(self, key, now=None):
        now = time.time() if now is None else now
        if not self.enabled:
            return "DISABLED"
        if self.provider != "groq" or self.model not in MODELS or self.language != "ru":
            return "UNSUPPORTED_CONFIGURATION"
        if not key:
            return "MISSING_KEY"
        # Operator attestation is necessary, not proof of the provider's billing state.
        if not self.zdr_verified or not 0 <= now - self.verified_at < 7 * 86400:
            return "FREE_TIER_AND_ZDR_CHECK_REQUIRED"
        return None


class ASRError(Exception):
    def __init__(self, code, retry=0):
        self.code, self.retry = code, retry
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


class GroqASRProvider:
    def __init__(self, key, config, transport=None):
        self._key, self.config = key, config
        self.client = httpx.AsyncClient(
            timeout=httpx.Timeout(connect=5, read=45, write=30, pool=5),
            trust_env=False,
            follow_redirects=False,
            transport=transport,
        )

    async def transcribe(self, audio):
        reason = self.config.unavailable(self._key)
        if reason:
            raise ASRError(reason)
        if not audio or len(audio) > self.config.max_file_size:
            raise ASRError("FILE_SIZE")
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
                if r.status_code == 429:
                    raise ASRError("QUOTA", retry_delay(r.headers))
                if r.status_code in (401, 403):
                    raise ASRError("CREDENTIALS")
                if r.status_code >= 500:
                    raise ASRError("TEMPORARY", 10)
                if r.status_code != 200:
                    raise ASRError("REJECTED")
                raw = bytearray()
                async for part in r.aiter_bytes(16384):
                    if len(raw) + len(part) > 1_000_000:
                        raise ASRError("INVALID_RESPONSE")
                    raw.extend(part)
                import json

                value = json.loads(raw)
                if not isinstance(value, dict):
                    raise ValueError()
                return value
        except (httpx.TimeoutException, asyncio.TimeoutError):
            raise ASRError("TIMEOUT", 15) from None
        except httpx.HTTPError:
            raise ASRError("NETWORK", 15) from None
        except (ValueError, TypeError):
            raise ASRError("INVALID_RESPONSE") from None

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
        CREATE TABLE IF NOT EXISTS vq_slots(id BLOB PRIMARY KEY,expires REAL NOT NULL);""")
        self.config = config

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
            for window, limit, audio in (
                (60, c.requests_minute, False),
                (86400, c.requests_day, False),
                (3600, c.hourly_audio_limit, True),
                (86400, c.daily_audio_limit, True),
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
        return {
            "reserved_requests_day": r[0],
            "reserved_audio_seconds_day": r[1],
            "remaining_requests_estimate": max(0, self.config.requests_day - r[0]),
            "remaining_seconds_estimate": max(0, self.config.daily_audio_limit - r[1]),
        }

    def close(self):
        self.db.close()


def transcript_quality(value, duration):
    """Missing confidence fields are not invented: require confirmation in that case."""
    if not isinstance(value, dict):
        return None, "INVALID_RESPONSE"
    text = value.get("text")
    if not isinstance(text, str) or not text.strip() or len(text) > 6000:
        return None, "EMPTY_OR_LONG"
    text = re.sub(r"\s+", " ", text).strip()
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
