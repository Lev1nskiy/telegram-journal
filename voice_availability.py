"""Central Voice Availability Manager for Telegram Journal 2.5.6.1 RC.

One authoritative evaluation of operator attestation, privacy gates,
configuration and runtime failure state.  The legacy ``unavailable()`` codes
remain available for backward compatibility; new diagnostics expose distinct
machine-readable states and Russian operator explanations.

No network request and no secret value is ever logged or returned.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import math
import time

# Published Groq Free Plan limits for Whisper models (verified 2026-12-17):
# https://console.groq.com/docs/rate-limits
# Organization-wide rolling limits; the owner must still check /settings/limits.
PROVIDER_FREE_LIMITS = {
    "requests_minute": 10,
    "requests_day": 100,
    "hourly_audio_limit": 1800,
    "daily_audio_limit": 7200,
}
MODEL_SPECS = {
    "whisper-large-v3-turbo": {
        "cost_per_hour_usd": 0.04,
        "wer_percent": 12.0,
        "translation": False,
    },
    "whisper-large-v3": {
        "cost_per_hour_usd": 0.111,
        "wer_percent": 10.3,
        "translation": True,
    },
}
FREE_TIER_MAX_FILE_BYTES = 25 * 1024 * 1024
MIN_BILLED_AUDIO_SECONDS = 10

AVAILABLE = "AVAILABLE"
ATTESTATION_EXPIRING = "ATTESTATION_EXPIRING"
ATTESTATION_EXPIRED = "ATTESTATION_EXPIRED"
ATTESTATION_REQUIRED = "ATTESTATION_REQUIRED"
PROVIDER_UNAVAILABLE = "PROVIDER_UNAVAILABLE"
AUTH_FAILED = "AUTH_FAILED"
RATE_LIMITED = "RATE_LIMITED"
QUOTA_EXHAUSTED = "QUOTA_EXHAUSTED"
PRIVACY_BLOCKED = "PRIVACY_BLOCKED"
MODEL_UNAVAILABLE = "MODEL_UNAVAILABLE"
WORKER_UNHEALTHY = "WORKER_UNHEALTHY"
RECOVERING = "RECOVERING"
DISABLED = "DISABLED"
READY = "READY"  # legacy alias used by older machine readers

LEGACY_ATTESTATION = "FREE_TIER_AND_ZDR_CHECK_REQUIRED"
ATTESTATION_TTL_SECONDS = 7 * 86400
ATTESTATION_EXPIRING_WINDOW = 3 * 86400
FUTURE_SKEW_SECONDS = 300

# rank: 1=7 days, 2=3 days, 3=24 hours, 4=expired.
# For a 7-day attestation the 7-day threshold is reached immediately and is
# sent at most once per attestation as an initial/7-day reminder.
NOTICE_THRESHOLDS = (
    (1, 7 * 86400, "expires_in_7d"),
    (2, 3 * 86400, "expires_in_3d"),
    (3, 86400, "expires_in_24h"),
    (4, 0, "expired"),
)


@dataclass(frozen=True)
class VoiceAvailability:
    state: str
    ready: bool
    reason: str
    legacy_reason: str | None
    detail: str
    provider: str
    model: str
    verified_at: int | None
    expires_at: int | None
    remaining_seconds: int | None
    attestation_fresh: bool
    degraded: bool
    subsystem_status: str

    def as_dict(self) -> dict:
        return asdict(self)


def _finite_number(value) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def _result(
    state: str,
    *,
    ready: bool,
    reason: str,
    legacy: str | None,
    detail: str,
    config,
    verified_at=None,
    expires_at=None,
    remaining=None,
    fresh=False,
) -> VoiceAvailability:
    provider = str(getattr(config, "provider", "groq") or "groq")
    model = str(getattr(config, "model", "") or "")
    operational = bool(ready)
    return VoiceAvailability(
        state=state,
        ready=operational,
        reason=reason,
        legacy_reason=legacy,
        detail=detail,
        provider=provider,
        model=model,
        verified_at=verified_at if isinstance(verified_at, int) else None,
        expires_at=expires_at if isinstance(expires_at, int) else None,
        remaining_seconds=remaining,
        attestation_fresh=bool(fresh),
        degraded=not operational,
        subsystem_status="HEALTHY" if operational and state == AVAILABLE else (
            "HEALTHY_WITH_WARNING" if operational else "DEGRADED"
        ),
    )


def evaluate_voice_availability(config, key: str, now: float | None = None) -> VoiceAvailability:
    """Evaluate static configuration, privacy and operator attestation."""
    now = time.time() if now is None else float(now)
    if config is None:
        class _Empty:
            enabled = False
            provider = "groq"
            model = ""
        config = _Empty()
    if not bool(getattr(config, "enabled", False)):
        return _result(
            DISABLED, ready=False, reason="DISABLED", legacy="DISABLED",
            detail="Голосовой контур отключён в конфигурации оператора.",
            config=config,
        )
    provider = getattr(config, "provider", "")
    model = getattr(config, "model", "")
    language = getattr(config, "language", "")
    if provider != "groq" or language != "ru":
        return _result(
            PRIVACY_BLOCKED, ready=False, reason="UNSUPPORTED_CONFIGURATION",
            legacy="UNSUPPORTED_CONFIGURATION",
            detail="Голосовой контур разрешён только для Groq ASR и русского языка.",
            config=config,
        )
    from voice_asr import MODELS
    if model not in MODELS:
        return _result(
            MODEL_UNAVAILABLE, ready=False, reason="UNSUPPORTED_MODEL",
            legacy="UNSUPPORTED_CONFIGURATION",
            detail="Указанная модель распознавания не входит в разрешённый список.",
            config=config,
        )
    if not isinstance(key, str) or not key.strip():
        return _result(
            AUTH_FAILED, ready=False, reason="MISSING_KEY", legacy="MISSING_KEY",
            detail="Не задан ключ Groq API. Проверьте voice.env на сервере.",
            config=config,
        )
    verified_raw = getattr(config, "verified_at", 0)
    if verified_raw in (0, None):
        return _result(
            ATTESTATION_REQUIRED, ready=False, reason="FREE_TIER_ATTESTATION_REQUIRED",
            legacy=LEGACY_ATTESTATION,
            detail="Подтверждение условий Free tier и ZDR ещё не зарегистрировано.",
            config=config, expires_at=None, remaining=None,
        )
    if not _finite_number(verified_raw) or verified_raw < 0:
        return _result(
            PRIVACY_BLOCKED, ready=False, reason="INVALID_ATTESTATION",
            legacy=LEGACY_ATTESTATION,
            detail="Дата подтверждения условий Groq имеет некорректный формат.",
            config=config,
        )
    verified_int = int(verified_raw)
    if verified_raw > now + FUTURE_SKEW_SECONDS:
        return _result(
            PRIVACY_BLOCKED, ready=False, reason="ATTESTATION_IN_FUTURE",
            legacy=LEGACY_ATTESTATION,
            detail="Дата подтверждения условий Groq находится в будущем.",
            config=config, verified_at=verified_int,
            expires_at=int(verified_raw + ATTESTATION_TTL_SECONDS),
        )
    expires_at = int(verified_raw + ATTESTATION_TTL_SECONDS)
    remaining = int(math.floor(expires_at - now))
    if now < verified_raw:
        return _result(
            PRIVACY_BLOCKED, ready=False, reason="INVALID_ATTESTATION",
            legacy=LEGACY_ATTESTATION,
            detail="Дата подтверждения условий Groq некорректна.",
            config=config, verified_at=verified_int,
            expires_at=expires_at, remaining=remaining,
        )
    if remaining <= 0:
        return _result(
            ATTESTATION_EXPIRED, ready=False, reason="ATTESTATION_EXPIRED",
            legacy=LEGACY_ATTESTATION,
            detail="Истёк срок подтверждения условий обработки данных Groq.",
            config=config, verified_at=verified_int, expires_at=expires_at,
            remaining=0, fresh=False,
        )
    if not bool(getattr(config, "zdr_verified", False)):
        return _result(
            PRIVACY_BLOCKED, ready=False, reason="ZDR_NOT_VERIFIED",
            legacy=LEGACY_ATTESTATION,
            detail="Не подтверждена обработка данных Groq с Zero Data Retention.",
            config=config, verified_at=verified_int, expires_at=expires_at,
            remaining=remaining, fresh=False,
        )
    if remaining <= ATTESTATION_EXPIRING_WINDOW:
        return _result(
            ATTESTATION_EXPIRING, ready=True, reason="ATTESTATION_EXPIRING",
            legacy=None,
            detail="Срок подтверждения условий Groq скоро истекает; голосовые пока работают.",
            config=config, verified_at=verified_int, expires_at=expires_at,
            remaining=remaining, fresh=True,
        )
    return _result(
        AVAILABLE, ready=True, reason=READY, legacy=None,
        detail="Голосовой контур доступен.",
        config=config, verified_at=verified_int, expires_at=expires_at,
        remaining=remaining, fresh=True,
    )


def attestation_notice_due(verified_at, now: float | None = None, *,
                           ttl: int = ATTESTATION_TTL_SECONDS,
                           last_rank: int = 0) -> tuple[int, str | None, int | None]:
    """Return (rank, key, remaining) for the most urgent un-notified level.

    Levels already passed before the first observation are folded into the
    highest due level, so a restarted process never emits a burst of stale
    warnings.  ``last_rank`` is persisted per attestation timestamp.
    """
    if not _finite_number(verified_at) or verified_at <= 0:
        return 0, None, None
    now = time.time() if now is None else float(now)
    expires_at = float(verified_at) + ttl
    remaining = int(math.floor(expires_at - now))
    due_rank, due_key = 0, None
    if remaining <= 0:
        due_rank, due_key = 4, "expired"
    elif remaining <= 86400:
        due_rank, due_key = 3, "expires_in_24h"
    elif remaining <= 3 * 86400:
        due_rank, due_key = 2, "expires_in_3d"
    elif remaining <= 7 * 86400:
        due_rank, due_key = 1, "expires_in_7d"
    if due_rank <= last_rank:
        return 0, None, remaining
    return due_rank, due_key, remaining


def format_duration_ru(seconds: int | None) -> str:
    if seconds is None:
        return "неизвестно"
    seconds = max(0, int(seconds))
    days, tail = divmod(seconds, 86400)
    hours, tail = divmod(tail, 3600)
    minutes = tail // 60
    if days:
        return f"{days} дн. {hours} ч."
    if hours:
        return f"{hours} ч. {minutes} мин."
    return f"{minutes} мин."


def format_timestamp_utc(timestamp: int | None) -> str:
    if not isinstance(timestamp, int) or timestamp <= 0:
        return "не указан"
    return time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(timestamp))


def operator_explanation(av: VoiceAvailability) -> str:
    """Human Russian explanation without raw machine statuses or secrets."""
    remaining = format_duration_ru(av.remaining_seconds)
    if av.state == AVAILABLE:
        return "Голосовые сообщения распознаются. Подтверждение условий обработки данных Groq действительно до " + format_timestamp_utc(av.expires_at) + "."
    if av.state == ATTESTATION_EXPIRING:
        return f"Голосовые сообщения работают. Подтверждение условий обработки данных Groq истекает {format_timestamp_utc(av.expires_at)} (осталось {remaining})."
    if av.state in (ATTESTATION_EXPIRED, ATTESTATION_REQUIRED):
        return "Голосовой контур временно недоступен. Причина: истёк срок подтверждения условий обработки данных Groq."
    if av.state == PRIVACY_BLOCKED:
        return "Голосовой контур временно недоступен. Причина: обработка голосовых запрещена действующими условиями приватности или конфигурацией."
    if av.state == AUTH_FAILED:
        return "Голосовой контур временно недоступен. Причина: ошибка авторизации или отсутствие ключа Groq API."
    if av.state == RATE_LIMITED:
        return "Достигнут лимит распознавания. Обработка голосовых временно ограничена провайдером. Основные функции Telegram Journal продолжают работать."
    if av.state == QUOTA_EXHAUSTED:
        return "Исчерпана дневная квота распознавания Groq. Основные функции Telegram Journal продолжают работать; обработка возобновится после сброса лимита."
    if av.state == MODEL_UNAVAILABLE:
        return "Голосовой контур временно недоступен. Причина: выбранная модель распознавания недоступна."
    if av.state == PROVIDER_UNAVAILABLE:
        return "Голосовой контур временно недоступен. Причина: провайдер распознавания временно не отвечает."
    if av.state == RECOVERING:
        return "Голосовой контур восстанавливается после временной ошибки провайдера."
    if av.state == DISABLED:
        return "Голосовой контур отключён в конфигурации оператора."
    return "Голосовой контур временно недоступен."


def operator_action(av: VoiceAvailability) -> str:
    if av.state in (ATTESTATION_EXPIRED, ATTESTATION_REQUIRED):
        return "Обновите подтверждение условий Free tier, ZDR и отсутствия платного тарифа Groq по руководству VOICE_RECOVERY_GUIDE.md."
    if av.state == ATTESTATION_EXPIRING:
        return "Проверьте условия Groq и заранее обновите подтверждение."
    if av.state == PRIVACY_BLOCKED:
        return "Проверьте VOICE_ZDR_VERIFIED и настройки приватности; обход запрещён."
    if av.state == AUTH_FAILED:
        return "Проверьте действующий ключ Groq API в защищённом voice.env; не отправляйте ключ в чат."
    if av.state == RATE_LIMITED:
        return "Повторные попытки ограничены; дождитесь завершения паузы провайдера."
    if av.state == QUOTA_EXHAUSTED:
        return "Дождитесь сброса дневного лимита или проверьте лимиты организации в консоли Groq."
    if av.state == MODEL_UNAVAILABLE:
        return "Проверьте доступность whisper-large-v3-turbo в консоли Groq."
    if av.state in (PROVIDER_UNAVAILABLE, RECOVERING):
        return "Основные функции работают; голосовые восстановятся автоматически после паузы."
    if av.state == DISABLED:
        return "Включите голосовой контур в voice.env при наличии подтверждений."
    return "Дополнительных действий не требуется."


def public_availability(av: VoiceAvailability) -> dict:
    """Machine-readable, secret-free representation for health and commands."""
    return {
        "state": av.state,
        "availability": av.state,
        "ready": av.ready,
        "reason": av.reason,
        "legacy_reason": av.legacy_reason,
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
        "attestation_fresh": av.attestation_fresh,
        "degraded": av.degraded,
        "subsystem_status": av.subsystem_status,
    }
