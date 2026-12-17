"""Central Voice Availability Manager for Telegram Journal 2.5.6.1 RC.

One authoritative evaluation of operator attestation, privacy gates,
configuration and runtime failure state.  The legacy ``unavailable()`` codes
remain available for backward compatibility; new diagnostics expose distinct
machine-readable states and Russian operator explanations.

Attestation policy v2 (2026-12-17): there is no calendar TTL and no automatic
transfer of a paid account.  The owner's explicit confirmation is valid until
provider policy, configuration scope or observed organization terms change;
those events require a new confirmation.  No network request and no secret
value is ever logged or returned.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import json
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

CURRENT_ATTESTATION_POLICY = 2
ATTESTATION_POLICY_ENV = "VOICE_ATTESTATION_POLICY"
ATTESTATION_SCOPE_ENV = "VOICE_ATTESTATION_SCOPE"

AVAILABLE = "AVAILABLE"
# Deprecated states kept as named constants for backwards compatibility.
# Policy v2 has no calendar expiry and never emits them.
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
FUTURE_SKEW_SECONDS = 300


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


def attestation_scope(provider="groq", model="", language="ru",
                      policy=CURRENT_ATTESTATION_POLICY) -> str:
    """Stable fingerprint of material voice configuration reviewed by owner.

    Raw operator limit values are intentionally excluded because effective
    limits are clamped to published Free caps; a change of provider, model,
    language, policy version or published Free caps changes the scope.
    """
    payload = json.dumps(
        {
            "policy": int(policy),
            "provider": str(provider),
            "model": str(model),
            "language": str(language),
            "free_limits": dict(sorted(PROVIDER_FREE_LIMITS.items())),
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]


def expected_attestation_scope(config) -> str:
    return attestation_scope(
        getattr(config, "provider", "groq"),
        getattr(config, "model", ""),
        getattr(config, "language", "ru"),
        getattr(config, "attestation_policy", CURRENT_ATTESTATION_POLICY),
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
        expires_at=None,
        remaining_seconds=None,
        attestation_fresh=bool(fresh),
        degraded=not operational,
        subsystem_status="HEALTHY" if operational and state == AVAILABLE else (
            "HEALTHY_WITH_WARNING" if operational else "DEGRADED"
        ),
    )


def evaluate_voice_availability(config, key: str, now: float | None = None) -> VoiceAvailability:
    """Evaluate static configuration, privacy and event-driven attestation."""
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
            config=config,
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
        )
    if now < verified_raw:
        return _result(
            PRIVACY_BLOCKED, ready=False, reason="INVALID_ATTESTATION",
            legacy=LEGACY_ATTESTATION,
            detail="Дата подтверждения условий Groq некорректна.",
            config=config, verified_at=verified_int,
        )
    if not bool(getattr(config, "zdr_verified", False)):
        return _result(
            PRIVACY_BLOCKED, ready=False, reason="ZDR_NOT_VERIFIED",
            legacy=LEGACY_ATTESTATION,
            detail="Не подтверждена обработка данных Groq с Zero Data Retention.",
            config=config, verified_at=verified_int,
        )
    policy = getattr(config, "attestation_policy", CURRENT_ATTESTATION_POLICY)
    if not isinstance(policy, int) or isinstance(policy, bool) or policy != CURRENT_ATTESTATION_POLICY:
        return _result(
            ATTESTATION_REQUIRED, ready=False, reason="ATTESTATION_POLICY_REVIEW_REQUIRED",
            legacy=LEGACY_ATTESTATION,
            detail="Политика подтверждения условий Groq обновлена; требуется однократное подтверждение владельца по актуальной инструкции.",
            config=config, verified_at=verified_int,
        )
    scope = getattr(config, "attestation_scope", "")
    expected = expected_attestation_scope(config)
    if scope:
        if not isinstance(scope, str) or scope != expected:
            return _result(
                ATTESTATION_REQUIRED, ready=False, reason="ATTESTATION_SCOPE_CHANGED",
                legacy=LEGACY_ATTESTATION,
                detail="Настройки голосового контура изменились после подтверждения условий Groq; требуется повторное подтверждение владельца.",
                config=config, verified_at=verified_int,
            )
    # An owner confirmation remains valid without a calendar expiry.  Material
    # changes (policy version, provider/model/language/free caps or observed
    # organization limits) trigger explicit re-confirmation instead.
    return _result(
        AVAILABLE, ready=True, reason=READY, legacy=None,
        detail="Голосовой контур доступен.",
        config=config, verified_at=verified_int, fresh=True,
    )


def attestation_notice_due(verified_at, now: float | None = None, *,
                           ttl: int | None = None,
                           last_rank: int = 0) -> tuple[int, str | None, int | None]:
    """Deprecated compatibility helper: policy v2 has no scheduled notices."""
    return 0, None, None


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
    if av.state == AVAILABLE:
        return (
            "Голосовые сообщения распознаются. Подтверждение условий обработки данных Groq "
            f"зарегистрировано {format_timestamp_utc(av.verified_at)}; срок действия не ограничен, "
            "повторное подтверждение потребуется при изменении настроек или условий провайдера."
        )
    if av.state == ATTESTATION_REQUIRED:
        return "Голосовой контур временно недоступен. Причина: " + av.detail
    if av.state in (ATTESTATION_EXPIRING, ATTESTATION_EXPIRED):
        return "Голосовой контур временно недоступен. Причина: требуется актуальное подтверждение условий обработки данных Groq."
    if av.state == PRIVACY_BLOCKED:
        return "Голосовой контур временно недоступен. Причина: " + av.detail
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
    if av.state == ATTESTATION_REQUIRED:
        return (
            "Проверьте условия Free tier, ZDR и отсутствия платного тарифа Groq и обновите "
            "подтверждение по инструкции VOICE_RECOVERY_GUIDE.md."
        )
    if av.state in (ATTESTATION_EXPIRING, ATTESTATION_EXPIRED):
        return "Обновите подтверждение условий Groq по инструкции VOICE_RECOVERY_GUIDE.md."
    if av.state == PRIVACY_BLOCKED:
        return "Проверьте VOICE_ZDR_VERIFIED и настройки приватности; обход запрещён."
    if av.state == AUTH_FAILED:
        return "Проверьте действующий ключ Groq API в защищённом voice.env; не отправляйте ключ в чат."
    if av.state == RATE_LIMITED:
        return "Повторные попытки ограничены; дождитесь завершения паузы провайдера."
    if av.state == QUOTA_EXHAUSTED:
        return "Дождитесь сброса дневного лимита или проверьте лимиты организации в консоли Groq."
    if av.state == MODEL_UNAVAILABLE:
        return "Проверьте доступность выбранной модели в консоли Groq."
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
