"""Voice Recovery QA — attestation lifecycle and availability (2.5.6.1 RC).

Pure unit tests with synthetic timestamps and temporary files; no Telegram or
network access. Groups: Attestation lifecycle (>=30), Voice availability (>=30).
"""

from __future__ import annotations

from dataclasses import replace
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if os.name == "nt":
    from qa.local_qa_2511 import windows_import_compat
    windows_import_compat()

from voice_asr import VoiceConfig, FreeTierQuotaManager
from voice_availability import (
    ATTESTATION_REQUIRED, AUTH_FAILED, AVAILABLE, CURRENT_ATTESTATION_POLICY,
    DISABLED, MODEL_UNAVAILABLE, PRIVACY_BLOCKED, PROVIDER_UNAVAILABLE,
    QUOTA_EXHAUSTED, RATE_LIMITED, RECOVERING, attestation_scope,
    evaluate_voice_availability, expected_attestation_scope,
    operator_action, operator_explanation, public_availability,
)
from voice_runtime import VoiceRuntime
from ops import voice_attestation as attestation

BASE = 1_800_000_000
KEY = "synthetic-placeholder-key-never-real"


def cfg(**changes):
    base = VoiceConfig(enabled=True, provider="groq", model="whisper-large-v3-turbo",
                       language="ru", verified_at=BASE, zdr_verified=True)
    return replace(base, **changes)


def make_env(folder: Path, *, mode=0o600, extra=""):
    env = folder / "voice.env"
    env.write_text(
        "VOICE_ENABLED=1\n"
        "GROQ_API_KEY=" + KEY + "\n"
        "VOICE_ASR_PROVIDER=groq\n"
        "VOICE_ASR_MODEL=whisper-large-v3-turbo\n"
        "VOICE_ASR_LANGUAGE=ru\n"
        "VOICE_FREE_TIER_VERIFIED_AT=0\n"
        "VOICE_ZDR_VERIFIED=0\n" + extra,
        encoding="utf-8",
    )
    env.chmod(mode)
    meta = folder / "voice-attestation.json"
    return env, meta


def confirm_env(folder: Path, now=BASE, **kwargs):
    env, meta = make_env(folder)
    params = dict(
        provider="groq", source="console.groq.com Billing/Data Controls checked",
        confirmed_by="owner", now=now, free_tier=True, zdr=True,
        no_payment_method=True,
    )
    params.update(kwargs)
    return attestation.confirm(env, meta, **params), env, meta


# ---------------------------------------------------------------------------
# Attestation lifecycle: event-driven policy v2 (no calendar TTL)
# ---------------------------------------------------------------------------
ATTESTATION_CASES = []
def _att(name):
    def deco(fn):
        ATTESTATION_CASES.append((name, fn))
        return fn
    return deco


def _env_values(env):
    return dict(line.split("=", 1) for line in env.read_text(encoding="utf-8").splitlines()
                if "=" in line and not line.startswith("#"))


@_att("confirm_records_policy_scope_and_no_calendar_expiry")
def _(t):
    with tempfile.TemporaryDirectory() as d:
        result, env, meta = confirm_env(Path(d), now=BASE)
        t.assertEqual(result["status"], "UPDATED")
        t.assertEqual(result["verified_at"], BASE)
        t.assertEqual(result["policy_version"], CURRENT_ATTESTATION_POLICY)
        t.assertEqual(result["scope"], attestation_scope("groq", "whisper-large-v3-turbo", "ru"))
        t.assertNotIn("expires_at", result)
        t.assertNotIn("ttl_days", result)
        data = json.loads(meta.read_text(encoding="utf-8"))
        t.assertEqual(data["format"], 2)
        t.assertEqual(data["policy_mode"], "event_driven_no_calendar_expiry")
        t.assertEqual(data["provider"], "groq")
        t.assertEqual(data["conditions"], {"free_tier": True, "zdr": True, "no_payment_method": True})
        t.assertNotIn("expires_at", data)
        t.assertIn("review_triggers", data)
        if os.name != "nt":
            t.assertEqual(meta.stat().st_mode & 0o777, 0o600)
            t.assertEqual(env.stat().st_mode & 0o777, 0o600)
        values = _env_values(env)
        t.assertEqual(values["VOICE_FREE_TIER_VERIFIED_AT"], str(BASE))
        t.assertEqual(values["VOICE_ZDR_VERIFIED"], "1")
        t.assertEqual(values["VOICE_ATTESTATION_POLICY"], str(CURRENT_ATTESTATION_POLICY))
        t.assertEqual(values["VOICE_ATTESTATION_SCOPE"], result["scope"])
        t.assertEqual(values["GROQ_API_KEY"], KEY)


@_att("confirm_rejects_missing_free_tier_flag")
def _(t):
    with tempfile.TemporaryDirectory() as d:
        env, meta = make_env(Path(d))
        with t.assertRaises(attestation.AttestationError):
            attestation.confirm(env, meta, source="checked", free_tier=False, zdr=True, no_payment_method=True)


@_att("confirm_rejects_missing_zdr_flag")
def _(t):
    with tempfile.TemporaryDirectory() as d:
        env, meta = make_env(Path(d))
        with t.assertRaises(attestation.AttestationError):
            attestation.confirm(env, meta, source="checked", free_tier=True, zdr=False, no_payment_method=True)


@_att("confirm_rejects_missing_no_payment_flag")
def _(t):
    with tempfile.TemporaryDirectory() as d:
        env, meta = make_env(Path(d))
        with t.assertRaises(attestation.AttestationError):
            attestation.confirm(env, meta, source="checked", free_tier=True, zdr=True, no_payment_method=False)


@_att("confirm_rejects_other_provider")
def _(t):
    with tempfile.TemporaryDirectory() as d:
        env, meta = make_env(Path(d))
        with t.assertRaises(attestation.AttestationError):
            attestation.confirm(env, meta, provider="other", source="checked", free_tier=True, zdr=True, no_payment_method=True)


@_att("confirm_rejects_empty_source")
def _(t):
    with tempfile.TemporaryDirectory() as d:
        env, meta = make_env(Path(d))
        with t.assertRaises(attestation.AttestationError):
            attestation.confirm(env, meta, source="  ", free_tier=True, zdr=True, no_payment_method=True)


@_att("confirm_rejects_multiline_source")
def _(t):
    with tempfile.TemporaryDirectory() as d:
        env, meta = make_env(Path(d))
        with t.assertRaises(attestation.AttestationError):
            attestation.confirm(env, meta, source="line1\nline2", free_tier=True, zdr=True, no_payment_method=True)


@_att("confirm_rejects_legacy_fixed_ttl_parameter")
def _(t):
    with tempfile.TemporaryDirectory() as d:
        env, meta = make_env(Path(d))
        with t.assertRaises(attestation.AttestationError):
            attestation.confirm(env, meta, source="checked", ttl_days=7, free_tier=True, zdr=True, no_payment_method=True)


@_att("confirm_rejects_group_readable_env")
def _(t):
    with tempfile.TemporaryDirectory() as d:
        env, meta = make_env(Path(d))
        real_stat = Path.stat
        def fake_stat(path, *args, **kwargs):
            if Path(path) == env:
                return type("S", (), {"st_mode": 0o100644})()
            return real_stat(path, *args, **kwargs)
        with patch.object(attestation.os, "name", "posix"), patch.object(Path, "stat", fake_stat):
            with t.assertRaises(attestation.AttestationError):
                attestation.confirm(env, meta, source="checked", free_tier=True, zdr=True, no_payment_method=True)


@_att("confirm_rejects_symlink_env")
def _(t):
    with tempfile.TemporaryDirectory() as d:
        env, meta = make_env(Path(d))
        link = Path(d) / "link.env"
        with patch.object(Path, "is_symlink", return_value=True):
            with t.assertRaises(attestation.AttestationError):
                attestation.confirm(link, meta, source="checked", free_tier=True, zdr=True, no_payment_method=True)


@_att("confirm_rejects_missing_key_without_printing")
def _(t):
    with tempfile.TemporaryDirectory() as d:
        env, meta = make_env(Path(d))
        env.write_text(env.read_text(encoding="utf-8").replace("GROQ_API_KEY=" + KEY, "GROQ_API_KEY="), encoding="utf-8")
        with t.assertRaises(attestation.AttestationError):
            attestation.confirm(env, meta, source="checked", free_tier=True, zdr=True, no_payment_method=True)


@_att("confirm_rejects_provider_mismatch_in_env")
def _(t):
    with tempfile.TemporaryDirectory() as d:
        env, meta = make_env(Path(d))
        env.write_text(env.read_text(encoding="utf-8").replace("VOICE_ASR_PROVIDER=groq", "VOICE_ASR_PROVIDER=other"), encoding="utf-8")
        with t.assertRaises(attestation.AttestationError):
            attestation.confirm(env, meta, source="checked", free_tier=True, zdr=True, no_payment_method=True)


@_att("confirm_rejects_unknown_model")
def _(t):
    with tempfile.TemporaryDirectory() as d:
        env, meta = make_env(Path(d))
        env.write_text(env.read_text(encoding="utf-8").replace("whisper-large-v3-turbo", "whisper-unknown"), encoding="utf-8")
        with t.assertRaises(attestation.AttestationError):
            attestation.confirm(env, meta, source="checked", free_tier=True, zdr=True, no_payment_method=True)


@_att("confirm_rejects_unsupported_language")
def _(t):
    with tempfile.TemporaryDirectory() as d:
        env, meta = make_env(Path(d))
        env.write_text(env.read_text(encoding="utf-8").replace("VOICE_ASR_LANGUAGE=ru", "VOICE_ASR_LANGUAGE=en"), encoding="utf-8")
        with t.assertRaises(attestation.AttestationError):
            attestation.confirm(env, meta, source="checked", free_tier=True, zdr=True, no_payment_method=True)


@_att("confirm_is_idempotent_without_ttl_after_many_days")
def _(t):
    with tempfile.TemporaryDirectory() as d:
        result, env, meta = confirm_env(Path(d), now=BASE)
        original_env = env.read_bytes()
        original_meta = meta.read_bytes()
        again = attestation.confirm(env, meta, source=result["source"], now=BASE + 60 * 86400,
                                    free_tier=True, zdr=True, no_payment_method=True)
        t.assertEqual(again["status"], "UNCHANGED")
        t.assertEqual(env.read_bytes(), original_env)
        t.assertEqual(meta.read_bytes(), original_meta)


@_att("confirm_force_refreshes_current_attestation")
def _(t):
    with tempfile.TemporaryDirectory() as d:
        result, env, meta = confirm_env(Path(d), now=BASE)
        again = attestation.confirm(env, meta, source=result["source"], now=BASE + 120,
                                    free_tier=True, zdr=True, no_payment_method=True, force=True)
        t.assertEqual(again["status"], "UPDATED")
        t.assertEqual(again["verified_at"], BASE + 120)


@_att("confirm_new_source_records_new_owner_confirmation")
def _(t):
    with tempfile.TemporaryDirectory() as d:
        result, env, meta = confirm_env(Path(d), now=BASE)
        again = attestation.confirm(env, meta, source="console.groq.com rechecked after event", now=BASE + 86400,
                                    free_tier=True, zdr=True, no_payment_method=True)
        t.assertEqual(again["status"], "UPDATED")
        t.assertEqual(again["verified_at"], BASE + 86400)
        t.assertEqual(json.loads(meta.read_text(encoding="utf-8"))["source"],
                      "console.groq.com rechecked after event")


@_att("confirm_preserves_unrelated_env_comments_and_limits")
def _(t):
    with tempfile.TemporaryDirectory() as d:
        env, meta = make_env(Path(d))
        original = env.read_text(encoding="utf-8")
        attestation.confirm(env, meta, source="checked", now=BASE, free_tier=True, zdr=True, no_payment_method=True)
        text = env.read_text(encoding="utf-8")
        for line in original.splitlines():
            if line.startswith(("VOICE_ENABLED", "GROQ_API_KEY", "VOICE_ASR_")):
                t.assertIn(line, text)


@_att("confirm_does_not_touch_key_even_if_other_fields_change")
def _(t):
    with tempfile.TemporaryDirectory() as d:
        result, env, meta = confirm_env(Path(d), now=BASE)
        values = _env_values(env)
        t.assertEqual(values["GROQ_API_KEY"], KEY)
        t.assertNotIn(KEY, json.dumps(result))
        t.assertFalse(result["secret_printed"])


@_att("confirm_updates_env_missing_attestation_lines")
def _(t):
    with tempfile.TemporaryDirectory() as d:
        env = Path(d) / "voice.env"
        env.write_text("VOICE_ENABLED=1\nGROQ_API_KEY=" + KEY + "\n", encoding="utf-8")
        env.chmod(0o600)
        result = attestation.confirm(env, Path(d) / "meta.json", source="checked", now=BASE,
                                     free_tier=True, zdr=True, no_payment_method=True)
        t.assertEqual(result["status"], "UPDATED")
        text = env.read_text(encoding="utf-8")
        t.assertIn("VOICE_FREE_TIER_VERIFIED_AT=" + str(BASE), text)
        t.assertIn("VOICE_ATTESTATION_POLICY=" + str(CURRENT_ATTESTATION_POLICY), text)
        t.assertIn("VOICE_ATTESTATION_SCOPE=" + result["scope"], text)


@_att("status_current_confirmation_available_without_expiry")
def _(t):
    with tempfile.TemporaryDirectory() as d:
        _result, env, meta = confirm_env(Path(d), now=BASE)
        status = attestation.status(env, meta, now=BASE + 60)
        t.assertEqual(status["state"], AVAILABLE)
        t.assertTrue(status["ready"])
        t.assertEqual(status["policy_version"], str(CURRENT_ATTESTATION_POLICY))
        t.assertTrue(status["scope_present"])
        t.assertIsNone(status["expires_at"])
        t.assertEqual(status["meta"]["confirmed_by"], "owner")
        t.assertEqual(status["meta"]["policy_mode"], "event_driven_no_calendar_expiry")
        t.assertNotIn(KEY, json.dumps(status))


@_att("status_after_8_days_remains_available_without_manual_renewal")
def _(t):
    with tempfile.TemporaryDirectory() as d:
        _result, env, meta = confirm_env(Path(d), now=BASE)
        status = attestation.status(env, meta, now=BASE + 8 * 86400)
        t.assertEqual(status["state"], AVAILABLE)
        t.assertTrue(status["ready"])
        t.assertIsNone(status["expires_at"])
        t.assertIsNone(status["remaining_seconds"])


@_att("status_after_year_remains_available")
def _(t):
    with tempfile.TemporaryDirectory() as d:
        _result, env, meta = confirm_env(Path(d), now=BASE)
        status = attestation.status(env, meta, now=BASE + 365 * 86400)
        t.assertEqual(status["state"], AVAILABLE)
        t.assertTrue(status["ready"])


@_att("status_missing_attestation_is_required")
def _(t):
    with tempfile.TemporaryDirectory() as d:
        env, meta = make_env(Path(d))
        status = attestation.status(env, meta, now=BASE)
        t.assertEqual(status["state"], ATTESTATION_REQUIRED)
        t.assertFalse(status["ready"])


@_att("status_legacy_policy_missing_requires_one_time_review")
def _(t):
    with tempfile.TemporaryDirectory() as d:
        env, meta = make_env(Path(d))
        env.write_text(env.read_text(encoding="utf-8").replace("VOICE_FREE_TIER_VERIFIED_AT=0", "VOICE_FREE_TIER_VERIFIED_AT=" + str(BASE)).replace("VOICE_ZDR_VERIFIED=0", "VOICE_ZDR_VERIFIED=1"), encoding="utf-8")
        status = attestation.status(env, meta, now=BASE + 60)
        t.assertEqual(status["state"], ATTESTATION_REQUIRED)
        t.assertEqual(status["reason"], "ATTESTATION_POLICY_REVIEW_REQUIRED")
        t.assertEqual(status["legacy_reason"], "FREE_TIER_AND_ZDR_CHECK_REQUIRED")


@_att("status_legacy_policy_one_requires_review")
def _(t):
    with tempfile.TemporaryDirectory() as d:
        env, meta = make_env(Path(d))
        env.write_text(env.read_text(encoding="utf-8").replace("VOICE_FREE_TIER_VERIFIED_AT=0", "VOICE_FREE_TIER_VERIFIED_AT=" + str(BASE)).replace("VOICE_ZDR_VERIFIED=0", "VOICE_ZDR_VERIFIED=1") + "VOICE_ATTESTATION_POLICY=1\n", encoding="utf-8")
        status = attestation.status(env, meta, now=BASE + 60)
        t.assertEqual((status["state"], status["reason"]), (ATTESTATION_REQUIRED, "ATTESTATION_POLICY_REVIEW_REQUIRED"))


@_att("status_model_change_after_confirmation_requires_review")
def _(t):
    with tempfile.TemporaryDirectory() as d:
        _result, env, meta = confirm_env(Path(d), now=BASE)
        env.write_text(env.read_text(encoding="utf-8").replace("VOICE_ASR_MODEL=whisper-large-v3-turbo", "VOICE_ASR_MODEL=whisper-large-v3"), encoding="utf-8")
        status = attestation.status(env, meta, now=BASE + 60)
        t.assertEqual((status["state"], status["reason"]), (ATTESTATION_REQUIRED, "ATTESTATION_SCOPE_CHANGED"))


@_att("status_scope_tamper_requires_review")
def _(t):
    with tempfile.TemporaryDirectory() as d:
        result, env, meta = confirm_env(Path(d), now=BASE)
        env.write_text(env.read_text(encoding="utf-8").replace(result["scope"], "0" * 32), encoding="utf-8")
        status = attestation.status(env, meta, now=BASE + 60)
        t.assertEqual((status["state"], status["reason"]), (ATTESTATION_REQUIRED, "ATTESTATION_SCOPE_CHANGED"))


@_att("status_missing_key_never_claims_available")
def _(t):
    with tempfile.TemporaryDirectory() as d:
        _result, env, meta = confirm_env(Path(d), now=BASE)
        env.write_text(env.read_text(encoding="utf-8").replace("GROQ_API_KEY=" + KEY, "GROQ_API_KEY="), encoding="utf-8")
        status = attestation.status(env, meta, now=BASE)
        t.assertEqual(status["state"], AUTH_FAILED)
        t.assertFalse(status["key_present"])


@_att("status_invalid_timestamp_is_privacy_blocked")
def _(t):
    with tempfile.TemporaryDirectory() as d:
        env, meta = make_env(Path(d))
        env.write_text(env.read_text(encoding="utf-8").replace("VOICE_FREE_TIER_VERIFIED_AT=0", "VOICE_FREE_TIER_VERIFIED_AT=not-a-number"), encoding="utf-8")
        status = attestation.status(env, meta, now=BASE)
        t.assertEqual(status["state"], PRIVACY_BLOCKED)
        t.assertFalse(status["ready"])


@_att("status_zdr_disabled_after_confirmation_privacy_blocked")
def _(t):
    with tempfile.TemporaryDirectory() as d:
        _result, env, meta = confirm_env(Path(d), now=BASE)
        env.write_text(env.read_text(encoding="utf-8").replace("VOICE_ZDR_VERIFIED=1", "VOICE_ZDR_VERIFIED=0"), encoding="utf-8")
        status = attestation.status(env, meta, now=BASE + 60)
        t.assertEqual((status["state"], status["reason"]), (PRIVACY_BLOCKED, "ZDR_NOT_VERIFIED"))


@_att("status_future_timestamp_privacy_blocked")
def _(t):
    with tempfile.TemporaryDirectory() as d:
        env, meta = make_env(Path(d))
        env.write_text(env.read_text(encoding="utf-8").replace("VOICE_FREE_TIER_VERIFIED_AT=0", "VOICE_FREE_TIER_VERIFIED_AT=" + str(BASE + 1000)).replace("VOICE_ZDR_VERIFIED=0", "VOICE_ZDR_VERIFIED=1") + "VOICE_ATTESTATION_POLICY=2\n", encoding="utf-8")
        status = attestation.status(env, meta, now=BASE)
        t.assertEqual((status["state"], status["reason"]), (PRIVACY_BLOCKED, "ATTESTATION_IN_FUTURE"))


@_att("metadata_roundtrip_contains_no_secret")
def _(t):
    with tempfile.TemporaryDirectory() as d:
        result, env, meta = confirm_env(Path(d), now=BASE)
        raw = meta.read_text(encoding="utf-8")
        t.assertNotIn(KEY, raw)
        data = json.loads(raw)
        t.assertEqual(data["format"], 2)
        t.assertTrue(data["not_a_provider_billing_api"])
        t.assertEqual(len(data["policy_urls"]), 5)
        t.assertFalse(data["provider_checks"]["zdr_and_billing_api_available"])
        t.assertEqual(data["scope_components"]["free_limits"]["requests_day"], 100)
        t.assertEqual(data["scope"], result["scope"])


@_att("cli_status_rejects_unreadable_env_without_traceback")
def _(t):
    with tempfile.TemporaryDirectory() as d:
        env, meta = make_env(Path(d))
        real_stat = Path.stat
        def fake_stat(path, *args, **kwargs):
            if Path(path) == env:
                return type("S", (), {"st_mode": 0o100644})()
            return real_stat(path, *args, **kwargs)
        with patch.object(attestation.os, "name", "posix"), patch.object(Path, "stat", fake_stat):
            t.assertEqual(attestation.main(["status", "--env", str(env), "--meta", str(meta)]), 2)


@_att("confirm_rejects_non_positive_now")
def _(t):
    with tempfile.TemporaryDirectory() as d:
        env, meta = make_env(Path(d))
        with t.assertRaises(attestation.AttestationError):
            attestation.confirm(env, meta, source="checked", now=-1, free_tier=True, zdr=True, no_payment_method=True)


@_att("scope_is_stable_across_legacy_raw_limit_values")
def _(t):
    a = cfg(requests_minute=18, requests_day=1800, hourly_audio_limit=6480, daily_audio_limit=25920)
    b = cfg()
    t.assertEqual(expected_attestation_scope(a), expected_attestation_scope(b))
    t.assertEqual(expected_attestation_scope(a), attestation_scope("groq", "whisper-large-v3-turbo", "ru"))


@_att("scope_changes_with_model_language_or_policy_version")
def _(t):
    base = attestation_scope("groq", "whisper-large-v3-turbo", "ru", 2)
    t.assertNotEqual(base, attestation_scope("groq", "whisper-large-v3", "ru", 2))
    t.assertNotEqual(base, attestation_scope("groq", "whisper-large-v3-turbo", "en", 2))
    t.assertNotEqual(base, attestation_scope("groq", "whisper-large-v3-turbo", "ru", 3))


# Build the TestCase with one distinct method per lifecycle case.
AttestationLifecycleTest = type(
    "AttestationLifecycleTest", (unittest.TestCase,),
    {
        f"test_ATT{index:02d}_{name}": (lambda inner: (lambda self: inner(self)))(fn)
        for index, (name, fn) in enumerate(ATTESTATION_CASES, 1)
    },
)


# ---------------------------------------------------------------------------
# Voice availability: >=30 distinct cases
# ---------------------------------------------------------------------------
AVAILABILITY_CASES = []
def _av(name):
    def deco(fn):
        AVAILABILITY_CASES.append((name, fn))
        return fn
    return deco


@_av("available_ready_config_fresh")
def _(t):
    av = evaluate_voice_availability(cfg(), KEY, BASE + 60)
    t.assertEqual(av.state, AVAILABLE)
    t.assertTrue(av.ready and av.attestation_fresh and not av.degraded)


@_av("long_lived_confirmation_remains_available_after_30_days")
def _(t):
    av = evaluate_voice_availability(cfg(), KEY, BASE + 30 * 86400)
    t.assertEqual(av.state, AVAILABLE)
    t.assertTrue(av.ready and av.attestation_fresh and not av.degraded)
    t.assertIsNone(av.expires_at)
    t.assertIsNone(av.remaining_seconds)


@_av("long_lived_confirmation_remains_available_after_year")
def _(t):
    av = evaluate_voice_availability(cfg(), KEY, BASE + 365 * 86400)
    t.assertEqual(av.state, AVAILABLE)
    t.assertTrue(av.ready)


@_av("legacy_policy_requires_one_time_review")
def _(t):
    for policy in (0, 1):
        av = evaluate_voice_availability(cfg(attestation_policy=policy), KEY, BASE + 1)
        t.assertEqual((av.state, av.reason, av.legacy_reason, av.ready),
                      (ATTESTATION_REQUIRED, "ATTESTATION_POLICY_REVIEW_REQUIRED", "FREE_TIER_AND_ZDR_CHECK_REQUIRED", False))


@_av("changed_model_scope_requires_review")
def _(t):
    stale_scope = attestation_scope("groq", "whisper-large-v3", "ru")
    av = evaluate_voice_availability(cfg(attestation_scope=stale_scope), KEY, BASE + 1)
    t.assertEqual((av.state, av.reason, av.legacy_reason, av.ready),
                  (ATTESTATION_REQUIRED, "ATTESTATION_SCOPE_CHANGED", "FREE_TIER_AND_ZDR_CHECK_REQUIRED", False))


@_av("matching_scope_is_available")
def _(t):
    scope = attestation_scope("groq", "whisper-large-v3-turbo", "ru")
    av = evaluate_voice_availability(cfg(attestation_scope=scope), KEY, BASE + 1)
    t.assertEqual(av.state, AVAILABLE)
    t.assertTrue(av.ready)


@_av("legacy_raw_limits_do_not_invalidate_scope")
def _(t):
    scope = attestation_scope("groq", "whisper-large-v3-turbo", "ru")
    av = evaluate_voice_availability(cfg(attestation_scope=scope, requests_minute=18, requests_day=1800,
                                          hourly_audio_limit=6480, daily_audio_limit=25920), KEY, BASE + 1)
    t.assertEqual(av.state, AVAILABLE)
    t.assertTrue(av.ready)


@_av("missing_verified_at_is_attestation_required")
def _(t):
    av = evaluate_voice_availability(cfg(verified_at=0), KEY, BASE)
    t.assertEqual(av.state, ATTESTATION_REQUIRED)
    t.assertEqual(av.legacy_reason, "FREE_TIER_AND_ZDR_CHECK_REQUIRED")


@_av("negative_verified_at_invalid")
def _(t):
    av = evaluate_voice_availability(cfg(verified_at=-5), KEY, BASE)
    t.assertEqual(av.state, PRIVACY_BLOCKED)
    t.assertEqual(av.reason, "INVALID_ATTESTATION")


@_av("future_verified_at_invalid_outside_skew")
def _(t):
    av = evaluate_voice_availability(cfg(verified_at=BASE + 1000), KEY, BASE)
    t.assertEqual(av.state, PRIVACY_BLOCKED)
    t.assertEqual(av.reason, "ATTESTATION_IN_FUTURE")


@_av("small_clock_skew_future_is_clamped_safely")
def _(t):
    av = evaluate_voice_availability(cfg(verified_at=BASE + 120), KEY, BASE)
    t.assertFalse(av.ready)


@_av("non_numeric_verified_at_invalid")
def _(t):
    av = evaluate_voice_availability(cfg(verified_at="yesterday"), KEY, BASE)
    t.assertEqual(av.state, PRIVACY_BLOCKED)
    t.assertEqual(av.reason, "INVALID_ATTESTATION")


@_av("bool_verified_at_invalid")
def _(t):
    av = evaluate_voice_availability(cfg(verified_at=True), KEY, BASE)
    t.assertEqual(av.state, PRIVACY_BLOCKED)


@_av("nan_verified_at_invalid")
def _(t):
    av = evaluate_voice_availability(cfg(verified_at=float("nan")), KEY, BASE)
    t.assertEqual(av.state, PRIVACY_BLOCKED)


@_av("zdr_not_verified_privacy_blocked")
def _(t):
    av = evaluate_voice_availability(cfg(zdr_verified=False), KEY, BASE + 1)
    t.assertEqual((av.state, av.reason), (PRIVACY_BLOCKED, "ZDR_NOT_VERIFIED"))
    t.assertEqual(av.legacy_reason, "FREE_TIER_AND_ZDR_CHECK_REQUIRED")


@_av("missing_key_auth_failed")
def _(t):
    for key in ("", "   ", None):
        av = evaluate_voice_availability(cfg(), key, BASE)
        t.assertEqual((av.state, av.reason), (AUTH_FAILED, "MISSING_KEY"))
        t.assertEqual(av.legacy_reason, "MISSING_KEY")


@_av("unsupported_provider_privacy_blocked")
def _(t):
    av = evaluate_voice_availability(cfg(provider="other"), KEY, BASE)
    t.assertEqual(av.state, PRIVACY_BLOCKED)
    t.assertEqual(av.legacy_reason, "UNSUPPORTED_CONFIGURATION")


@_av("unsupported_language_privacy_blocked")
def _(t):
    av = evaluate_voice_availability(cfg(language="en"), KEY, BASE)
    t.assertEqual(av.state, PRIVACY_BLOCKED)
    t.assertEqual(av.legacy_reason, "UNSUPPORTED_CONFIGURATION")


@_av("unsupported_model_model_unavailable")
def _(t):
    av = evaluate_voice_availability(cfg(model="whisper-other"), KEY, BASE)
    t.assertEqual(av.state, MODEL_UNAVAILABLE)
    t.assertEqual(av.legacy_reason, "UNSUPPORTED_CONFIGURATION")


@_av("disabled_state")
def _(t):
    av = evaluate_voice_availability(cfg(enabled=False), KEY, BASE)
    t.assertEqual((av.state, av.legacy_reason), (DISABLED, "DISABLED"))
    t.assertFalse(av.ready)


@_av("legacy_unavailable_matches_availability_for_states")
def _(t):
    for c, expected in (
        (cfg(), None),
        (cfg(verified_at=0), "FREE_TIER_AND_ZDR_CHECK_REQUIRED"),
        (cfg(zdr_verified=False), "FREE_TIER_AND_ZDR_CHECK_REQUIRED"),
        (cfg(model="bad"), "UNSUPPORTED_CONFIGURATION"),
        (cfg(enabled=False), "DISABLED"),
    ):
        t.assertEqual(c.unavailable(KEY, BASE + 1), expected)


@_av("effective_limits_clamp_legacy_env_to_published_free_caps")
def _(t):
    c = cfg(requests_minute=18, requests_day=1800, hourly_audio_limit=6480, daily_audio_limit=25920)
    t.assertEqual(c.effective_limits(), {
        "requests_minute": 10, "requests_day": 100,
        "hourly_audio_limit": 1800, "daily_audio_limit": 7200,
    })
    t.assertEqual(VoiceConfig().requests_day, 100)


@_av("quota_manager_uses_effective_caps")
def _(t):
    with tempfile.TemporaryDirectory() as d:
        c = cfg(requests_minute=18, requests_day=1000, hourly_audio_limit=6480, daily_audio_limit=25920)
        q = FreeTierQuotaManager(Path(d) / "q.sqlite3", c)
        try:
            for _ in range(10):
                t.assertTrue(q.reserve(10, BASE)[0])
            allowed, due = q.reserve(10, BASE + 1)
            t.assertFalse(allowed)
            t.assertGreater(due, BASE)
            t.assertLessEqual(q.snapshot()["requests_day_limit"], 100)
        finally:
            q.close()


@_av("operator_explanation_states_are_russian_and_clear")
def _(t):
    explanations = [
        operator_explanation(evaluate_voice_availability(cfg(), KEY, BASE + 1)),
        operator_explanation(evaluate_voice_availability(cfg(verified_at=0), KEY, BASE + 1)),
        operator_explanation(evaluate_voice_availability(cfg(attestation_policy=1), KEY, BASE + 1)),
    ]
    t.assertTrue(any("доступ" in text.lower() for text in explanations))
    t.assertTrue(any("временно недоступен" in text.lower() for text in explanations))
    t.assertTrue(any("подтверждени" in operator_action(evaluate_voice_availability(cfg(verified_at=0), KEY, BASE)).lower() for _ in [0]))


@_av("public_availability_contains_machine_and_human_fields")
def _(t):
    payload = public_availability(evaluate_voice_availability(cfg(verified_at=0), KEY, BASE))
    for field in ("state", "ready", "reason", "verified_at", "expires_at", "remaining_seconds",
                  "attestation_fresh", "subsystem_status", "explanation", "action"):
        t.assertIn(field, payload)
    t.assertNotIn(KEY, json.dumps(payload))


@_av("runtime_available_and_legacy_ready_none")
def _(t):
    with tempfile.TemporaryDirectory() as d:
        rt = make_voice_runtime(Path(d), cfg(), KEY)
        try:
            with patch("voice_runtime.time.time", return_value=BASE + 10):
                av = rt.availability(BASE + 10)
                t.assertEqual(av.state, AVAILABLE)
                t.assertIsNone(rt.ready())
                snap = rt.snapshot()
                t.assertEqual(snap["availability"], AVAILABLE)
                t.assertEqual(snap["legacy_availability"], "READY")
                t.assertTrue(snap["ready"])
        finally:
            rt.quota.close()


@_av("runtime_auth_latch_returns_credentials_legacy")
def _(t):
    with tempfile.TemporaryDirectory() as d:
        rt = make_voice_runtime(Path(d), cfg(), KEY)
        try:
            rt.auth_failed = True
            rt.unavailable = "CREDENTIALS"
            av = rt.availability(BASE + 10)
            t.assertEqual(av.state, AUTH_FAILED)
            t.assertEqual(av.legacy_reason, "CREDENTIALS")
            with patch("voice_runtime.time.time", return_value=BASE + 10):
                t.assertEqual(rt.ready(), "CREDENTIALS")
        finally:
            rt.quota.close()


@_av("runtime_model_unavailable_state")
def _(t):
    with tempfile.TemporaryDirectory() as d:
        rt = make_voice_runtime(Path(d), cfg(), KEY)
        try:
            rt.model_unavailable = True
            t.assertEqual(rt.availability(BASE + 10).state, MODEL_UNAVAILABLE)
            t.assertFalse(rt.availability(BASE + 10).ready)
        finally:
            rt.quota.close()


@_av("runtime_breaker_open_and_half_open_states")
def _(t):
    with tempfile.TemporaryDirectory() as d:
        rt = make_voice_runtime(Path(d), cfg(), KEY)
        try:
            rt.breaker.clock = lambda: BASE
            for _ in range(3):
                rt.breaker.record_failure(BASE)
            t.assertEqual(rt.availability(BASE + 1).state, PROVIDER_UNAVAILABLE)
            t.assertFalse(rt.availability(BASE + 1).ready)
            half = rt.availability(BASE + 31)
            t.assertEqual(half.state, RECOVERING)
            t.assertTrue(half.ready)
            t.assertEqual(rt.breaker.state(BASE + 31), "HALF_OPEN")
        finally:
            rt.quota.close()


@_av("runtime_rate_limit_and_quota_exhausted_states")
def _(t):
    with tempfile.TemporaryDirectory() as d:
        rt = make_voice_runtime(Path(d), cfg(), KEY)
        try:
            rt.rate_blocked_until = BASE + 60
            rt.rate_kind = RATE_LIMITED
            av = rt.availability(BASE + 1)
            t.assertEqual((av.state, av.legacy_reason), (RATE_LIMITED, "QUOTA"))
            rt.rate_kind = QUOTA_EXHAUSTED
            av2 = rt.availability(BASE + 1)
            t.assertEqual((av2.state, av2.legacy_reason), (QUOTA_EXHAUSTED, "QUOTA"))
            rt.rate_blocked_until = 0
            t.assertEqual(rt.availability(BASE + 1).state, AVAILABLE)
        finally:
            rt.quota.close()


@_av("runtime_breaker_success_restores_available")
def _(t):
    with tempfile.TemporaryDirectory() as d:
        rt = make_voice_runtime(Path(d), cfg(), KEY)
        try:
            rt.breaker.record_failure(BASE)
            rt.breaker.record_success(BASE + 1)
            t.assertEqual(rt.breaker.state(BASE + 2), "CLOSED")
            t.assertEqual(rt.availability(BASE + 2).state, AVAILABLE)
        finally:
            rt.quota.close()


def make_voice_runtime(folder: Path, config, key):
    class Provider:
        async def close(self):
            pass
    class RuntimeStub:
        def __init__(self, folder):
            self.path = folder / "journal-99.sqlite3"
            self.stopping = type("Stop", (), {"is_set": lambda self: False})()
            self.primary_owner = None
            self.metrics = type("M", (), {"sample": lambda self, *a, **k: None})()
    runtime = VoiceRuntime(RuntimeStub(folder), provider=Provider(), config=config)
    runtime.key = key
    return runtime


AvailabilityTest = type(
    "VoiceAvailability2561Test", (unittest.TestCase,),
    {
        f"test_AV{index:02d}_{name}": (lambda inner: (lambda self: inner(self)))(fn)
        for index, (name, fn) in enumerate(AVAILABILITY_CASES, 1)
    },
)


class AvailabilityIntegrationTest(unittest.TestCase):
    def test_key_is_never_exposed_in_snapshot(self):
        with tempfile.TemporaryDirectory() as d:
            rt = make_voice_runtime(Path(d), cfg(), KEY)
            try:
                t = json.dumps(rt.snapshot())
                self.assertNotIn(KEY, t)
            finally:
                rt.quota.close()

    def test_legacy_ready_codes_for_all_static_blocks(self):
        cases = (
            (cfg(enabled=False), "DISABLED"),
            (cfg(provider="x"), "UNSUPPORTED_CONFIGURATION"),
            (cfg(model="x"), "UNSUPPORTED_CONFIGURATION"),
            (cfg(verified_at=0), "FREE_TIER_AND_ZDR_CHECK_REQUIRED"),
            (cfg(zdr_verified=False), "FREE_TIER_AND_ZDR_CHECK_REQUIRED"),
        )
        with tempfile.TemporaryDirectory() as d:
            for config, expected in cases:
                rt = make_voice_runtime(Path(d), config, KEY)
                try:
                    with patch("voice_runtime.time.time", return_value=BASE + 10):
                        self.assertEqual(rt.ready(), expected)
                finally:
                    rt.quota.close()

    def test_available_exports_snapshot_fields(self):
        with tempfile.TemporaryDirectory() as d:
            rt = make_voice_runtime(Path(d), cfg(), KEY)
            try:
                snap = rt.snapshot()
                self.assertEqual(snap["worker"]["status"], "RUNNING")
                self.assertEqual(snap["provider_status"]["endpoint"], "groq")
                self.assertEqual(snap["temporary_disk_bytes"], 0)
                self.assertIn("queue_by_state", snap)
                self.assertIn("rejected", snap)
            finally:
                rt.quota.close()


if __name__ == "__main__":
    unittest.main()
