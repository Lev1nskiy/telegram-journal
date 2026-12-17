"""Voice Recovery QA — provider error classification and retry helpers (2.5.6.1 RC).

All requests use httpx.MockTransport; no external network or real credentials.
Group: Provider errors (>=40 distinct cases).
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from email.utils import format_datetime
import json
import os
from pathlib import Path
import sys
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if os.name == "nt":
    from qa.local_qa_2511 import windows_import_compat
    windows_import_compat()

import httpx
from voice_asr import (
    ASRError, GroqASRProvider, VoiceCircuitBreaker, VoiceConfig,
    backoff_delay, retry_delay, transcript_quality,
)

AUDIO = b"OggS" + b"\x00" * 128
KEY = "synthetic-provider-test-key"
BASE = int(time.time())


def config(**changes):
    base = VoiceConfig(enabled=True, provider="groq", model="whisper-large-v3-turbo",
                       language="ru", verified_at=BASE, zdr_verified=True)
    return replace(base, **changes)


PROVIDER_CASES = []


def add(name, handler, *, code, state, retry=None, retry_after=None, audio=AUDIO,
        cfg=None, key=KEY, not_in=("PRIVATE", "synthetic-provider-test-key")):
    PROVIDER_CASES.append(dict(name=name, handler=handler, code=code, state=state,
                               retry=retry, retry_after=retry_after, audio=audio,
                               cfg=cfg or config(), key=key, not_in=not_in))


def status(status_code, *, headers=None, body=None, text=None, json_body=None):
    def handler(request):
        kwargs = {"status_code": status_code, "headers": headers or {}}
        if json_body is not None:
            kwargs["json"] = json_body
        elif text is not None:
            kwargs["text"] = text
        elif body is not None:
            kwargs["content"] = body
        return httpx.Response(**kwargs)
    return handler


def raise_exc(factory):
    def handler(request):
        raise factory("sensitive PRIVATE provider body", request=request)
    return handler


GOOD_JSON = {"text": "Купи молоко завтра", "language": "russian", "segments": []}
add("401_auth_plain", status(401), code="CREDENTIALS", state="AUTH_FAILED")
add("403_auth_plain", status(403), code="CREDENTIALS", state="AUTH_FAILED")
add("401_auth_secret_body_sanitized", status(401, json_body={"error": {"message": "PRIVATE synthetic-provider-test-key"}}), code="CREDENTIALS", state="AUTH_FAILED")
add("403_auth_secret_body_sanitized", status(403, text="PRIVATE synthetic-provider-test-key"), code="CREDENTIALS", state="AUTH_FAILED")
add("429_retry_after_1_rate_limit", status(429, headers={"Retry-After": "1"}), code="QUOTA", state="RATE_LIMITED", retry=1)
add("429_retry_after_12_rate_limit", status(429, headers={"Retry-After": "12"}), code="QUOTA", state="RATE_LIMITED", retry=12)
add("429_retry_after_3600_quota", status(429, headers={"Retry-After": "3600"}), code="QUOTA", state="QUOTA_EXHAUSTED", retry=3600)
add("429_retry_after_date", status(429, headers={"Retry-After": "Wed, 21 Oct 2099 07:28:00 GMT"}), code="QUOTA", state="QUOTA_EXHAUSTED")
add("429_body_rpd_quota", status(429, headers={"Retry-After": "5"}, json_body={"error": {"message": "Rate limit reached for requests per day (RPD)"}}), code="QUOTA", state="QUOTA_EXHAUSTED", retry=5)
add("429_body_tpd_quota", status(429, json_body={"error": {"message": "tokens per day limit"}}), code="QUOTA", state="QUOTA_EXHAUSTED")
add("429_body_billing_quota", status(429, json_body={"error": {"message": "billing account quota"}}), code="QUOTA", state="QUOTA_EXHAUSTED")
add("429_body_spend_limit_quota", status(429, json_body={"error": {"message": "spend limit reached"}}), code="QUOTA", state="QUOTA_EXHAUSTED")
add("429_body_blocked_api_access", status(429, json_body={"error": {"code": "blocked_api_access"}}), code="QUOTA", state="QUOTA_EXHAUSTED")
add("429_no_header_default_60", status(429), code="QUOTA", state="RATE_LIMITED", retry=60)
add("429_invalid_header_default_60", status(429, headers={"Retry-After": "not-a-number"}), code="QUOTA", state="RATE_LIMITED", retry=60)
add("429_fractional_header_floor_one", status(429, headers={"Retry-After": "0.1"}), code="QUOTA", state="RATE_LIMITED", retry=1)
add("429_negative_header_floor_one", status(429, headers={"Retry-After": "-5"}), code="QUOTA", state="RATE_LIMITED", retry=1)
add("429_unsupported_body_falls_back_rate_limit", status(429, headers={"Retry-After": "10"}, json_body={"error": {"message": "slow down"}}), code="QUOTA", state="RATE_LIMITED", retry=10)
add("500_temporary", status(500), code="TEMPORARY", state="PROVIDER_UNAVAILABLE", retry=10)
add("502_temporary", status(502), code="TEMPORARY", state="PROVIDER_UNAVAILABLE", retry=10)
add("503_retry_after_header", status(503, headers={"Retry-After": "7"}), code="TEMPORARY", state="PROVIDER_UNAVAILABLE", retry=10, retry_after=7)
add("504_temporary", status(504), code="TEMPORARY", state="PROVIDER_UNAVAILABLE", retry=10)
add("599_temporary", status(599), code="TEMPORARY", state="PROVIDER_UNAVAILABLE", retry=10)
add("404_model_unavailable", status(404), code="MODEL_UNAVAILABLE", state="MODEL_UNAVAILABLE")
add("400_model_not_found", status(400, json_body={"error": {"message": "model whisper-large-v3-turbo not found"}}), code="MODEL_UNAVAILABLE", state="MODEL_UNAVAILABLE")
add("400_model_decommissioned", status(400, json_body={"error": {"message": "model has been decommissioned"}}), code="MODEL_UNAVAILABLE", state="MODEL_UNAVAILABLE")
add("400_invalid_model", status(400, json_body={"error": {"message": "invalid model identifier"}}), code="MODEL_UNAVAILABLE", state="MODEL_UNAVAILABLE")
add("400_model_unavailable_word", status(400, json_body={"error": {"message": "model temporarily unavailable"}}), code="MODEL_UNAVAILABLE", state="MODEL_UNAVAILABLE")
add("400_other_rejected", status(400, text="PRIVATE RESPONSE"), code="REJECTED", state="REJECTED")
add("302_redirect_rejected_no_follow", status(302, headers={"Location": "https://example.invalid/"}), code="REJECTED", state="REJECTED")
add("204_empty_rejected", status(204), code="REJECTED", state="REJECTED")
add("418_teapot_rejected", status(418, text="PRIVATE"), code="REJECTED", state="REJECTED")
add("connect_timeout", raise_exc(httpx.ConnectTimeout), code="TIMEOUT", state="PROVIDER_UNAVAILABLE", retry=15)
add("read_timeout", raise_exc(httpx.ReadTimeout), code="TIMEOUT", state="PROVIDER_UNAVAILABLE", retry=15)
add("write_timeout", raise_exc(httpx.WriteTimeout), code="TIMEOUT", state="PROVIDER_UNAVAILABLE", retry=15)
add("pool_timeout", raise_exc(httpx.PoolTimeout), code="TIMEOUT", state="PROVIDER_UNAVAILABLE", retry=15)
add("connect_error", raise_exc(httpx.ConnectError), code="NETWORK", state="PROVIDER_UNAVAILABLE", retry=15)
add("remote_protocol_error", raise_exc(httpx.RemoteProtocolError), code="NETWORK", state="PROVIDER_UNAVAILABLE", retry=15)
add("invalid_json_response", status(200, text="not json PRIVATE"), code="INVALID_RESPONSE", state="PROVIDER_UNAVAILABLE")
add("json_list_not_object", status(200, json_body=[1, 2, 3]), code="INVALID_RESPONSE", state="PROVIDER_UNAVAILABLE")
add("json_scalar_not_object", status(200, json_body="text"), code="INVALID_RESPONSE", state="PROVIDER_UNAVAILABLE")
add("oversized_response_rejected", status(200, body=b"x" * 1_000_001), code="INVALID_RESPONSE", state="PROVIDER_UNAVAILABLE")
add("empty_audio_rejected_before_network", status(200, json_body=GOOD_JSON), code="FILE_SIZE", state="REJECTED", audio=b"")
add("oversized_audio_rejected_before_network", status(200, json_body=GOOD_JSON), code="FILE_SIZE", state="REJECTED", audio=b"OggS" + b"x" * (config().max_file_size + 1))
add("disabled_config_blocks_before_network", status(200, json_body=GOOD_JSON), code="DISABLED", state="DISABLED", cfg=config(enabled=False))
add("legacy_policy_attestation_blocks_before_network", status(200, json_body=GOOD_JSON), code="FREE_TIER_AND_ZDR_CHECK_REQUIRED", state="ATTESTATION_REQUIRED", cfg=config(attestation_policy=1))
add("changed_scope_blocks_before_network", status(200, json_body=GOOD_JSON), code="FREE_TIER_AND_ZDR_CHECK_REQUIRED", state="ATTESTATION_REQUIRED", cfg=config(attestation_scope="0" * 32))
add("future_attestation_blocks_before_network", status(200, json_body=GOOD_JSON), code="FREE_TIER_AND_ZDR_CHECK_REQUIRED", state="PRIVACY_BLOCKED", cfg=config(verified_at=BASE + 1000))
add("zdr_false_blocks_before_network", status(200, json_body=GOOD_JSON), code="FREE_TIER_AND_ZDR_CHECK_REQUIRED", state="PRIVACY_BLOCKED", cfg=config(zdr_verified=False))
add("missing_key_blocks_before_network", status(200, json_body=GOOD_JSON), code="MISSING_KEY", state="AUTH_FAILED", key="")
add("unsupported_model_blocks_before_network", status(200, json_body=GOOD_JSON), code="UNSUPPORTED_CONFIGURATION", state="MODEL_UNAVAILABLE", cfg=config(model="other"))
add("unsupported_language_blocks_before_network", status(200, json_body=GOOD_JSON), code="UNSUPPORTED_CONFIGURATION", state="PRIVACY_BLOCKED", cfg=config(language="en"))
add("unsupported_provider_blocks_before_network", status(200, json_body=GOOD_JSON), code="UNSUPPORTED_CONFIGURATION", state="PRIVACY_BLOCKED", cfg=config(provider="other"))


class VoiceProvider2561Test(unittest.IsolatedAsyncioTestCase):
    async def check_case(self, case):
        called = {"n": 0}
        def handler(request):
            called["n"] += 1
            return case["handler"](request)
        provider = GroqASRProvider(case["key"], case["cfg"], transport=httpx.MockTransport(handler))
        self.addAsyncCleanup(provider.close)
        with self.assertRaises(ASRError) as raised:
            await provider.transcribe(case["audio"])
        error = raised.exception
        self.assertEqual(error.code, case["code"], case["name"])
        self.assertEqual(error.state, case["state"], case["name"])
        if case["retry"] is not None:
            self.assertEqual(error.retry, case["retry"], case["name"])
        if case["retry_after"] is not None:
            self.assertEqual(error.retry_after, case["retry_after"], case["name"])
        if case["code"] in ("FILE_SIZE", "DISABLED", "MISSING_KEY", "UNSUPPORTED_CONFIGURATION",
                            "FREE_TIER_AND_ZDR_CHECK_REQUIRED"):
            self.assertEqual(called["n"], 0, "network must not be called for " + case["name"])
        rendered = str(error) + " " + repr(error.args) + " " + repr(error.detail)
        for secret in case["not_in"]:
            self.assertNotIn(secret, rendered, case["name"])

    async def test_good_response_returns_dict_and_uses_safe_multipart(self):
        captured = {}

        def handler(request):
            captured["body"] = b""
            captured["headers"] = dict(request.headers)
            captured["url"] = str(request.url)
            return httpx.Response(200, json=GOOD_JSON)

        provider = GroqASRProvider(KEY, config(), transport=httpx.MockTransport(handler))
        self.addAsyncCleanup(provider.close)
        result = await provider.transcribe(AUDIO)
        self.assertEqual(result, GOOD_JSON)
        self.assertEqual(captured["url"], "https://api.groq.com/openai/v1/audio/transcriptions")
        self.assertIn("authorization", captured["headers"])
        self.assertNotIn(KEY, str(result))

    async def test_request_has_no_prompt_url_ids_or_private_fields(self):
        seen = {}
        async def handler(request):
            body = await request.aread()
            seen["body"] = body
            return httpx.Response(200, json=GOOD_JSON)
        provider = GroqASRProvider(KEY, config(), transport=httpx.MockTransport(handler))
        self.addAsyncCleanup(provider.close)
        await provider.transcribe(AUDIO)
        body = seen["body"]
        for required in (b'name="language"\r\n\r\nru', b'name="response_format"\r\n\r\nverbose_json',
                         b'name="temperature"\r\n\r\n0', b'filename="audio.ogg"', b"OggS"):
            self.assertIn(required, body)
        for forbidden in (b'name="url"', b'name="prompt"', b'business_connection_id',
                          b"chat_id", b"bot-token", b"message_id", KEY.encode()):
            self.assertNotIn(forbidden, body)

    async def test_list_models_uses_official_supported_endpoint(self):
        seen = {}

        def handler(request):
            seen["url"] = str(request.url)
            seen["method"] = request.method
            seen["auth"] = request.headers.get("authorization", "")
            return httpx.Response(200, json={"object": "list", "data": [
                {"id": "whisper-large-v3-turbo", "active": True},
                {"id": "whisper-large-v3", "active": True},
                {"id": "retired-model", "active": False},
            ]})

        provider = GroqASRProvider(KEY, config(), transport=httpx.MockTransport(handler))
        self.addAsyncCleanup(provider.close)
        ids = await provider.list_models()
        self.assertEqual(ids, ["whisper-large-v3", "whisper-large-v3-turbo"])
        self.assertEqual(seen["url"], "https://api.groq.com/openai/v1/models")
        self.assertEqual(seen["method"], "GET")
        self.assertIn("Bearer " + KEY, seen["auth"])

    async def test_list_models_auth_and_rate_errors_are_classified_safely(self):
        for status_code, code, state in (
            (401, "CREDENTIALS", "AUTH_FAILED"),
            (403, "CREDENTIALS", "AUTH_FAILED"),
            (429, "QUOTA", "RATE_LIMITED"),
            (503, "MODELS_UNAVAILABLE", "PROVIDER_UNAVAILABLE"),
        ):
            def handler(request, status_code=status_code):
                return httpx.Response(status_code, json={"error": {"message": "PRIVATE " + KEY}})
            provider = GroqASRProvider(KEY, config(), transport=httpx.MockTransport(handler))
            self.addAsyncCleanup(provider.close)
            with self.assertRaises(ASRError) as raised:
                await provider.list_models()
            self.assertEqual((raised.exception.code, raised.exception.state), (code, state))
            self.assertNotIn(KEY, str(raised.exception))

    async def test_long_lived_current_policy_attestation_is_not_expired(self):
        provider = GroqASRProvider(
            KEY, config(verified_at=BASE - 30 * 86400),
            transport=httpx.MockTransport(lambda request: httpx.Response(200, json=GOOD_JSON)),
        )
        self.addAsyncCleanup(provider.close)
        self.assertEqual(await provider.transcribe(AUDIO), GOOD_JSON)

    async def test_rate_limit_headers_captured_without_secrets(self):
        def handler(request):
            return httpx.Response(200, json=GOOD_JSON, headers={
                "x-ratelimit-limit-requests": "100",
                "x-ratelimit-remaining-requests": "99",
                "x-ratelimit-reset-requests": "1m2s",
                "x-private-provider-debug": "PRIVATE " + KEY,
            })
        provider = GroqASRProvider(KEY, config(), transport=httpx.MockTransport(handler))
        self.addAsyncCleanup(provider.close)
        await provider.transcribe(AUDIO)
        self.assertEqual(provider.last_rate_limit, {
            "limit_requests": 100, "remaining_requests": 99, "reset_requests": "1m2s",
        })
        self.assertNotIn(KEY, json.dumps(provider.last_rate_limit))


for index, case in enumerate(PROVIDER_CASES, 1):
    async def _test(self, _case=case):
        await self.check_case(_case)
    setattr(
        VoiceProvider2561Test,
        f"test_PE{index:02d}_{case['name']}",
        _test,
    )


class RetryHelper2561Test(unittest.TestCase):
    def test_backoff_delay_grows_exponentially_with_jitter_zero(self):
        delays = [backoff_delay(i, base=2, cap=300, jitter=0) for i in range(1, 6)]
        self.assertEqual(delays, [2, 4, 8, 16, 32])

    def test_backoff_delay_caps_at_cap(self):
        self.assertEqual(backoff_delay(20, base=10, cap=120, jitter=0), 120)

    def test_backoff_delay_respects_retry_after_floor(self):
        self.assertEqual(backoff_delay(1, base=2, retry_after=120, jitter=0), 120)

    def test_backoff_delay_has_bounded_jitter(self):
        values = [backoff_delay(3, base=5, cap=300) for _ in range(20)]
        self.assertTrue(all(20 <= v <= 22.1 for v in values), values)
        self.assertGreater(len(set(values)), 1)

    def test_backoff_delay_rejects_nan_retry_after(self):
        self.assertEqual(backoff_delay(1, base=2, retry_after=float("nan"), jitter=0), 2)

    def test_retry_delay_parses_numeric_and_http_date(self):
        self.assertEqual(retry_delay({"retry-after": "12"}), 12)
        self.assertEqual(retry_delay({"retry-after": "0"}), 1)
        future = format_datetime(datetime.fromtimestamp(time.time() + 50, timezone.utc), usegmt=True)
        value = retry_delay({"retry-after": future})
        self.assertTrue(40 <= value <= 60, value)
        self.assertEqual(retry_delay({"retry-after": "bad"}), 60)


class TranscriptQuality2561Test(unittest.TestCase):
    def test_service_message_patterns_rejected(self):
        patterns = (
            "Продолжение следует...",
            "Спасибо за просмотр!",
            "Субтитры сделал DimaTorzok",
            "Редактор субтитров А.Синецкая",
            "Корректор субтитров И.Иванова",
            "Продолжение в следующей серии",
            "Подписывайтесь на канал!",
            "Спасибо за внимание.",
            "Всем спасибо!",
        )
        for text in patterns:
            with self.subTest(text=text):
                value, reason = transcript_quality({"text": text, "language": "russian",
                                                    "segments": [{"avg_logprob": -0.1, "no_speech_prob": 0.1, "compression_ratio": 1.1}]}, 3)
                self.assertIsNone(value)
                self.assertEqual(reason, "SERVICE_TRANSCRIPT")

    def test_real_short_russian_phrases_not_rejected_as_service(self):
        for text in ("Спасибо, всё готово.", "Продолжение отчёта завтра.", "Купи молоко завтра."):
            with self.subTest(text=text):
                value, reason = transcript_quality({"text": text, "language": "russian",
                                                    "segments": [{"avg_logprob": -0.2, "no_speech_prob": 0.05, "compression_ratio": 1.2}]}, 3)
                self.assertEqual(value, text)
                self.assertIn(reason, ("GOOD", "NEEDS_CONFIRMATION"))


class CircuitBreaker2561Test(unittest.TestCase):
    def test_threshold_opens_and_cooldown_doubles(self):
        breaker = VoiceCircuitBreaker(threshold=3, base_cooldown=10, max_cooldown=30)
        self.assertTrue(breaker.allow(100))
        breaker.record_failure(100)
        breaker.record_failure(101)
        self.assertEqual(breaker.state(102), "CLOSED")
        opens = breaker.record_failure(102)
        self.assertEqual(opens, 112)
        self.assertEqual(breaker.state(103), "OPEN")
        self.assertFalse(breaker.allow(103))
        self.assertEqual(breaker.state(112), "HALF_OPEN")
        self.assertTrue(breaker.allow(112))
        self.assertFalse(breaker.allow(112))  # single half-open probe

    def test_half_open_failure_reopens_with_longer_cooldown(self):
        breaker = VoiceCircuitBreaker(threshold=1, base_cooldown=10, max_cooldown=30)
        breaker.record_failure(100)
        self.assertEqual(breaker.state(110), "HALF_OPEN")
        self.assertTrue(breaker.allow(110))
        opens = breaker.record_failure(111)
        self.assertEqual(opens, 131)

    def test_success_closes_and_resets_failures(self):
        breaker = VoiceCircuitBreaker(threshold=2, base_cooldown=10)
        breaker.record_failure(100)
        breaker.record_failure(101)
        self.assertEqual(breaker.state(102), "OPEN")
        breaker.record_success(111)
        self.assertEqual(breaker.state(112), "CLOSED")
        self.assertTrue(breaker.allow(112))
        self.assertEqual(breaker.snapshot(112)["failures"], 0)


if __name__ == "__main__":
    unittest.main()
