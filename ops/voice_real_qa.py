#!/usr/bin/env python3
"""Owner-run synthetic Groq ASR QA for Telegram Journal 2.5.6.1 RC.

Runs on the VPS as root, reads /etc/telegram-journal/voice.env without ever
printing or copying GROQ_API_KEY, verifies the selected model through the
official GET /openai/v1/models endpoint, sends exactly one repository
synthetic OGG fixture to Groq, and writes only obfuscated aggregates. No
Telegram access, no profile database writes, no real voice messages.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path
import stat
import sys
import time

DEFAULT_STAGE = Path("/opt/telegram-journal-releases/2.5.6.1")
DEFAULT_ENV = Path("/etc/telegram-journal/voice.env")


def parse_env(path: Path):
    result = {}
    text = path.read_text(encoding="utf-8")
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        result[key] = value
    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--stage", type=Path, default=DEFAULT_STAGE)
    ap.add_argument("--env", type=Path, default=DEFAULT_ENV)
    ap.add_argument("--fixture", type=Path, default=None)
    ap.add_argument("--output", type=Path, default=None)
    args = ap.parse_args()
    stage = args.stage.resolve()

    def finish(payload, code):
        text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        if args.output:
            args.output.write_text(text, encoding="utf-8")
        print(json.dumps(payload, ensure_ascii=False))
        raise SystemExit(code)

    sys.path.insert(0, str(stage))
    from voice_asr import ASRError, GroqASRProvider, VoiceConfig, ogg_duration, transcript_quality
    from voice_availability import PROVIDER_FREE_LIMITS

    report = {
        "format": 2,
        "release": "2.5.6.1 RC",
        "synthetic_fixture_only": True,
        "secret_printed": False,
        "real_user_audio_sent": False,
        "zdr_and_billing_console_attestation_only": True,
    }
    env_path = args.env
    info = env_path.lstat()
    if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) & 0o077:
        report.update(status="BLOCKED", reason="VOICE_ENV_NOT_PRIVATE_0600")
        finish(report, 2)
    if os.geteuid() == 0 and info.st_uid != 0:
        report.update(status="BLOCKED", reason="VOICE_ENV_NOT_ROOT_OWNED")
        finish(report, 2)
    values = parse_env(env_path)
    key = values.get("GROQ_API_KEY", "")
    for name in ("VOICE_ENABLED", "VOICE_ASR_PROVIDER", "VOICE_ASR_MODEL", "VOICE_ASR_LANGUAGE",
                 "VOICE_ZDR_VERIFIED", "VOICE_FREE_TIER_VERIFIED_AT", "VOICE_DAILY_AUDIO_LIMIT",
                 "VOICE_HOURLY_AUDIO_LIMIT", "VOICE_REQUESTS_MINUTE", "VOICE_REQUESTS_DAY",
                 "VOICE_MAX_CONCURRENT_REQUESTS", "VOICE_MAX_DURATION", "VOICE_MAX_FILE_SIZE",
                 "VOICE_ATTESTATION_POLICY", "VOICE_ATTESTATION_SCOPE"):
        if name in values:
            os.environ[name] = values[name]
    cfg = VoiceConfig.environment()
    av = cfg.availability(key, time.time())
    report.update(
        provider=av.provider,
        model=av.model,
        availability_state=av.state,
        legacy_availability=av.legacy_reason,
        attestation_policy=cfg.attestation_policy,
        attestation_fresh=av.attestation_fresh,
        verified_at=av.verified_at,
        effective_limits=cfg.effective_limits(),
        zdr_verified=bool(cfg.zdr_verified),
    )
    if not av.ready:
        report.update(status="BLOCKED", reason=av.state, detail=av.reason)
        finish(report, 2)
    fixture = args.fixture or (stage / "nlp" / "voice" / "instruction.ogg")
    raw = fixture.read_bytes()
    if not raw.startswith(b"OggS") or not raw:
        report.update(status="FAILED", reason="FIXTURE_NOT_OGG")
        finish(report, 3)
    duration = ogg_duration(raw)
    report["fixture_bytes"] = len(raw)
    report["fixture_duration_seconds"] = duration
    report["fixture_sha256"] = hashlib.sha256(raw).hexdigest()[:16]

    async def run():
        provider = GroqASRProvider(key, cfg)
        try:
            models = await provider.list_models()
            report["models_checked"] = True
            report["model_available"] = cfg.model in models
            report["model_count"] = len(models)
            if not report["model_available"]:
                raise ASRError("MODEL_NOT_IN_MODELS", state="MODEL_UNAVAILABLE")
            response = None
            last_error = None
            for attempt in range(1, 4):
                started = time.monotonic()
                try:
                    response = await provider.transcribe(raw)
                    elapsed = time.monotonic() - started
                    last_error = None
                    break
                except ASRError as error:
                    last_error = error
                    if error.state != "PROVIDER_UNAVAILABLE" or attempt == 3:
                        raise
                    await asyncio.sleep(min(8.0, max(1.0, float(error.retry_after or error.retry or 2.0))))
            if response is None and last_error is not None:
                raise last_error
            rate = provider.last_rate_limit if isinstance(provider.last_rate_limit, dict) else {}
            report["observed_rate_limit"] = rate
            limit_requests = rate.get("limit_requests")
            if isinstance(limit_requests, int) and limit_requests > PROVIDER_FREE_LIMITS["requests_day"]:
                report.update(status="FAILED", reason="PROVIDER_LIMITS_MISMATCH_FREE_PLAN",
                              observed_limit_requests=limit_requests,
                              expected_free_limit_requests=PROVIDER_FREE_LIMITS["requests_day"])
                return False
            text, quality = transcript_quality(response, duration)
            language = str(response.get("language", ""))[:40] if isinstance(response, dict) else ""
            report.update(
                latency_ms=round(elapsed * 1000.0, 1),
                quality=quality,
                accepted=text is not None,
                text_length=len(text) if text else 0,
                text_sha256_prefix=hashlib.sha256(text.encode("utf-8")).hexdigest()[:16] if text else None,
                language=language,
                contains_expected_action_word=bool(text and "документ" in text.lower()),
            )
            ok = bool(text is not None and quality in ("GOOD", "ACCEPTABLE"))
            report["status"] = "PASS" if ok else "FAILED"
            return ok
        finally:
            await provider.close()

    try:
        ok = asyncio.run(run())
    except ASRError as error:
        report.update(status="FAILED", reason=str(error.code)[:40], state=error.state)
        finish(report, 3)
    except Exception as error:
        report.update(status="FAILED", reason="EXCEPTION_" + type(error).__name__)
        finish(report, 3)
    finish(report, 0 if ok else 3)


if __name__ == "__main__":
    main()
