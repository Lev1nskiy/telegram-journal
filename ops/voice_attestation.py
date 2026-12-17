#!/usr/bin/env python3
"""Safe, auditable operator attestation procedure for Groq voice processing.

The helper records only explicit owner confirmations. It never invents a
confirmation, never calls Groq, never prints or copies GROQ_API_KEY and keeps
the original voice.env permissions (root:root 0600 in production).

Policy v2 (2.5.6.1 RC): no calendar TTL.  An explicit owner confirmation stays
valid until material configuration/policy changes or the runtime observes a
provider plan/limit change; there is no arbitrary weekly re-confirmation.

Examples:
  python3 ops/voice_attestation.py status
  python3 ops/voice_attestation.py confirm \
      --confirm-free-tier --confirm-zdr --confirm-no-payment-method \
      --source "console.groq.com Billing + Data Controls checked by owner, 2026-12-17" \
      --confirmed-by owner
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DEFAULT_ENV = Path("/etc/telegram-journal/voice.env")
DEFAULT_META = Path("/etc/telegram-journal/voice-attestation.json")
ATTESTATION_KEYS = (
    "VOICE_FREE_TIER_VERIFIED_AT",
    "VOICE_ZDR_VERIFIED",
    "VOICE_ATTESTATION_POLICY",
    "VOICE_ATTESTATION_SCOPE",
)
POLICY_MODE = "event_driven_no_calendar_expiry"


class AttestationError(ValueError):
    pass


def _iso(stamp) -> str | None:
    if not isinstance(stamp, (int, float)) or isinstance(stamp, bool):
        return None
    return datetime.fromtimestamp(int(stamp), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _read_env(path: Path) -> tuple[str, dict[str, str]]:
    path = Path(path)
    if path.is_symlink():
        raise AttestationError("voice.env не должен быть символической ссылкой")
    if not path.is_file():
        raise AttestationError("voice.env не найден")
    info = path.stat()
    if os.name != "nt" and info.st_mode & 0o077:
        raise AttestationError("voice.env должен быть закрыт от группы и других (0600)")
    text = path.read_text(encoding="utf-8")
    values = {}
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        name, value = line.split("=", 1)
        values[name.strip()] = value.strip().strip('"').strip("'")
    return text, values


def _atomic_write(path: Path, data: bytes, mode: int) -> None:
    path = Path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".voice-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            if hasattr(os, "fchmod"):
                os.fchmod(stream.fileno(), mode)
            stream.flush()
            os.fsync(stream.fileno())
        if not hasattr(os, "fchmod"):
            os.chmod(name, mode)
        os.replace(name, path)
        if os.name != "nt":
            directory = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
    finally:
        try:
            os.unlink(name)
        except FileNotFoundError:
            pass


def _render_env(text: str, verified_at: int, policy: int, scope: str, zdr: bool = True) -> str:
    replacements = {
        "VOICE_FREE_TIER_VERIFIED_AT": str(int(verified_at)),
        "VOICE_ZDR_VERIFIED": "1" if zdr else "0",
        "VOICE_ATTESTATION_POLICY": str(int(policy)),
        "VOICE_ATTESTATION_SCOPE": str(scope),
    }
    found = set()
    lines = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            name = line.split("=", 1)[0].strip()
            if name in replacements:
                lines.append(f"{name}={replacements[name]}")
                found.add(name)
                continue
        lines.append(line)
    for name in ATTESTATION_KEYS:
        if name not in found:
            lines.append(f"{name}={replacements[name]}")
    return "\n".join(lines) + "\n"


def _meta(path: Path | None) -> dict:
    if path is None or not Path(path).is_file() or Path(path).is_symlink():
        return {}
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _config_from_env(values: dict[str, str]):
    from voice_asr import VoiceConfig
    raw_verified = values.get("VOICE_FREE_TIER_VERIFIED_AT", "0") or "0"
    raw_policy = values.get("VOICE_ATTESTATION_POLICY", "0") or "0"
    try:
        verified_at = int(raw_verified)
    except (TypeError, ValueError):
        verified_at = -1
    try:
        policy = int(raw_policy)
    except (TypeError, ValueError):
        policy = -1
    return VoiceConfig(
        enabled=values.get("VOICE_ENABLED") == "1",
        provider=values.get("VOICE_ASR_PROVIDER", "groq"),
        model=values.get("VOICE_ASR_MODEL", "whisper-large-v3-turbo"),
        language=values.get("VOICE_ASR_LANGUAGE", "ru"),
        verified_at=verified_at,
        zdr_verified=values.get("VOICE_ZDR_VERIFIED") == "1",
        attestation_policy=policy,
        attestation_scope=values.get("VOICE_ATTESTATION_SCOPE", ""),
    )


def status(env_path=DEFAULT_ENV, meta_path=DEFAULT_META, now=None):
    from voice_availability import evaluate_voice_availability, public_availability
    now = time.time() if now is None else float(now)
    _text, values = _read_env(Path(env_path))
    key_present = bool(values.get("GROQ_API_KEY", "").strip())
    config = _config_from_env(values)
    availability = evaluate_voice_availability(config, "present" if key_present else "", now)
    meta = _meta(meta_path)
    result = {
        "format": 2,
        "policy_mode": POLICY_MODE,
        "provider": values.get("VOICE_ASR_PROVIDER", "groq"),
        "model": values.get("VOICE_ASR_MODEL", config.model),
        "language": values.get("VOICE_ASR_LANGUAGE", "ru"),
        "enabled": values.get("VOICE_ENABLED") == "1",
        "key_present": key_present,
        "verified_at": values.get("VOICE_FREE_TIER_VERIFIED_AT"),
        "zdr_verified_flag": values.get("VOICE_ZDR_VERIFIED"),
        "policy_version": values.get("VOICE_ATTESTATION_POLICY"),
        "scope_present": bool(values.get("VOICE_ATTESTATION_SCOPE")),
        "checked_at_utc": _iso(now),
        "meta": {
            key: meta.get(key)
            for key in ("format", "policy_mode", "policy_version", "scope", "provider", "model",
                        "language", "source", "confirmed_by", "verified_at", "confirmed_at_utc",
                        "conditions", "review_triggers", "not_a_provider_billing_api")
            if meta.get(key) is not None
        },
        **public_availability(availability),
    }
    return result


def confirm(env_path=DEFAULT_ENV, meta_path=DEFAULT_META, *, provider="groq",
            source, confirmed_by="owner", now=None, ttl_days=None,
            free_tier=False, zdr=False, no_payment_method=False, force=False):
    from voice_asr import MODELS
    from voice_availability import (
        CURRENT_ATTESTATION_POLICY, PROVIDER_FREE_LIMITS, attestation_scope,
    )
    if ttl_days is not None:
        raise AttestationError(
            "Фиксированный TTL подтверждения отменён в политике v2; используется событийная модель"
        )
    if provider != "groq":
        raise AttestationError("Поддерживается только проверенный провайдер groq")
    if not (free_tier and zdr and no_payment_method):
        raise AttestationError(
            "Требуются явные подтверждения: --confirm-free-tier, --confirm-zdr, --confirm-no-payment-method"
        )
    if not isinstance(source, str) or not source.strip() or len(source.strip()) > 300:
        raise AttestationError("Укажите источник подтверждения (1-300 символов)")
    if any(ch in source for ch in "\r\n\x00"):
        raise AttestationError("Источник подтверждения должен быть одной строкой")
    if not isinstance(confirmed_by, str) or not confirmed_by.strip() or len(confirmed_by.strip()) > 80:
        raise AttestationError("Укажите, кто подтвердил условия")
    now = time.time() if now is None else float(now)
    stamp = int(now)
    if stamp <= 0:
        raise AttestationError("Некорректная дата подтверждения")
    env_path = Path(env_path)
    meta_path = Path(meta_path)
    text, values = _read_env(env_path)
    if values.get("VOICE_ASR_PROVIDER", "groq") != provider:
        raise AttestationError("Провайдер в voice.env не совпадает с подтверждаемым")
    if values.get("VOICE_ASR_LANGUAGE", "ru") != "ru":
        raise AttestationError("Язык voice.env должен быть ru")
    if not values.get("GROQ_API_KEY", "").strip():
        raise AttestationError("В voice.env отсутствует GROQ_API_KEY")
    model = values.get("VOICE_ASR_MODEL", MODELS[0])
    if model not in MODELS:
        raise AttestationError("Модель voice.env не входит в разрешённый список")
    language = values.get("VOICE_ASR_LANGUAGE", "ru")
    policy = CURRENT_ATTESTATION_POLICY
    scope = attestation_scope(provider, model, language, policy)
    previous = _meta(meta_path)
    existing_stamp = 0
    try:
        existing_stamp = int(values.get("VOICE_FREE_TIER_VERIFIED_AT", "0") or "0")
    except (TypeError, ValueError):
        existing_stamp = 0
    same = bool(
        existing_stamp > 0
        and values.get("VOICE_ZDR_VERIFIED") == "1"
        and values.get("VOICE_ATTESTATION_POLICY") == str(policy)
        and values.get("VOICE_ATTESTATION_SCOPE") == scope
        and previous.get("format") == 2
        and previous.get("policy_version") == policy
        and previous.get("scope") == scope
        and previous.get("provider") == provider
        and previous.get("model") == model
        and previous.get("source") == source.strip()
        and previous.get("confirmed_by") == confirmed_by.strip()
        and previous.get("verified_at") == existing_stamp
        and previous.get("conditions", {}).get("free_tier") is True
        and previous.get("conditions", {}).get("zdr") is True
        and previous.get("conditions", {}).get("no_payment_method") is True
    )
    if same and not force:
        return {
            "status": "UNCHANGED",
            "policy_mode": POLICY_MODE,
            "policy_version": policy,
            "scope": scope,
            "provider": provider,
            "model": model,
            "language": language,
            "verified_at": existing_stamp,
            "verified_at_utc": _iso(existing_stamp),
            "source": source.strip(),
            "confirmed_by": confirmed_by.strip(),
            "key_unchanged": True,
            "secret_printed": False,
        }
    new_text = _render_env(text, stamp, policy, scope, zdr=True)
    meta = {
        "format": 2,
        "policy_mode": POLICY_MODE,
        "policy_version": policy,
        "scope": scope,
        "scope_components": {
            "provider": provider,
            "model": model,
            "language": language,
            "free_limits": dict(sorted(PROVIDER_FREE_LIMITS.items())),
            "policy_version": policy,
        },
        "provider": provider,
        "model": model,
        "language": language,
        "verified_at": stamp,
        "verified_at_utc": _iso(stamp),
        "source": source.strip(),
        "confirmed_by": confirmed_by.strip(),
        "confirmed_at_utc": _iso(now),
        "conditions": {
            "free_tier": True,
            "zdr": True,
            "no_payment_method": True,
        },
        "review_triggers": [
            "provider_model_or_language_change",
            "provider_free_limits_or_policy_version_change",
            "provider_reported_plan_or_limit_change",
            "owner_requested_review",
        ],
        "provider_checks": {
            "models_endpoint": "GET https://api.groq.com/openai/v1/models",
            "rate_limit_headers": [
                "x-ratelimit-limit-requests",
                "x-ratelimit-remaining-requests",
                "x-ratelimit-reset-requests",
            ],
            "zdr_and_billing_api_available": False,
            "zdr_and_billing_manual_console_check_only": True,
        },
        "policy_urls": [
            "https://console.groq.com/docs/rate-limits",
            "https://console.groq.com/docs/billing-faqs",
            "https://console.groq.com/docs/your-data",
            "https://console.groq.com/docs/speech-to-text",
            "https://console.groq.com/docs/models",
        ],
        "not_a_provider_billing_api": True,
    }
    _atomic_write(env_path, new_text.encode("utf-8"), 0o600)
    _atomic_write(
        meta_path,
        (json.dumps(meta, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
        0o600,
    )
    # Defensive verification: the key line must be byte-for-byte unchanged.
    _new_text, new_values = _read_env(env_path)
    if new_values.get("GROQ_API_KEY") != values.get("GROQ_API_KEY"):
        raise AttestationError("Внутренняя ошибка: ключ не должен изменяться")
    return {
        "status": "UPDATED",
        "policy_mode": POLICY_MODE,
        "policy_version": policy,
        "scope": scope,
        "provider": provider,
        "model": model,
        "language": language,
        "verified_at": stamp,
        "verified_at_utc": _iso(stamp),
        "source": source.strip(),
        "confirmed_by": confirmed_by.strip(),
        "key_unchanged": True,
        "secret_printed": False,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for name in ("status", "confirm"):
        item = sub.add_parser(name)
        item.add_argument("--env", type=Path, default=DEFAULT_ENV)
        item.add_argument("--meta", type=Path, default=DEFAULT_META)
        item.add_argument("--json", action="store_true")
        if name == "confirm":
            item.add_argument("--provider", default="groq")
            item.add_argument("--source", required=True)
            item.add_argument("--confirmed-by", default="owner")
            item.add_argument("--confirm-free-tier", action="store_true")
            item.add_argument("--confirm-zdr", action="store_true")
            item.add_argument("--confirm-no-payment-method", action="store_true")
            item.add_argument("--force", action="store_true")
            item.add_argument("--ttl-days", type=int, default=None,
                              help="Устаревший параметр; политика v2 не использует календарный TTL")
    args = parser.parse_args(argv)
    try:
        if args.action == "status":
            result = status(args.env, args.meta)
        else:
            result = confirm(
                args.env, args.meta, provider=args.provider, source=args.source,
                confirmed_by=args.confirmed_by, ttl_days=args.ttl_days,
                free_tier=args.confirm_free_tier, zdr=args.confirm_zdr,
                no_payment_method=args.confirm_no_payment_method, force=args.force,
            )
    except (AttestationError, OSError) as error:
        print("VOICE_ATTESTATION_ERROR: " + str(error), file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        for key, value in result.items():
            if isinstance(value, (dict, list)):
                value = json.dumps(value, ensure_ascii=False)
            print(f"{key}={value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
