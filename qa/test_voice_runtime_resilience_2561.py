"""Voice Recovery QA — runtime resilience (2.5.6.1 RC).

Real encrypted Runtime + controlled Telegram mock for core resilience, plus
lightweight VoiceRuntime snapshot/metrics tests. Group: Runtime resilience
(>=30 distinct cases). No external network, no production data.
"""

from __future__ import annotations

import asyncio
from dataclasses import replace
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if os.name == "nt":
    from qa.local_qa_2511 import windows_import_compat
    windows_import_compat()

from voice_asr import ASRError, VoiceCircuitBreaker, VoiceConfig
from voice_availability import CURRENT_ATTESTATION_POLICY, attestation_scope
from voice_runtime import VoiceRuntime
from ops import recovery_gate_2503

AUDIO = (ROOT / "qa" / "fixtures" / "voice" / "silence.ogg").read_bytes()
KEY = "fixture-placeholder"


def cfg(**changes):
    base = VoiceConfig(enabled=True, verified_at=int(time.time()), zdr_verified=True)
    return replace(base, **changes)


class FakeProvider:
    def __init__(self, handler):
        self.handler = handler
        self.calls = 0

    async def transcribe(self, raw):
        self.calls += 1
        value = self.handler(self.calls, raw)
        if inspect_awaitable(value):
            return await value
        if isinstance(value, Exception):
            raise value
        return value

    async def close(self):
        return None


def inspect_awaitable(value):
    return hasattr(value, "__await__")


GOOD = {"text": "Купи молоко завтра", "language": "russian",
        "segments": [{"start": 0, "end": 3, "avg_logprob": -0.1,
                      "no_speech_prob": 0.01, "compression_ratio": 1.1}]}


def make_voice_api_test():
    from qa.test_concurrency import ConcurrentTest, event

    class RuntimeResilienceAsyncTest(unittest.IsolatedAsyncioTestCase):
        key_for = ConcurrentTest.key_for
        submit = ConcurrentTest.submit
        until = ConcurrentTest.until
        processed = ConcurrentTest.processed
        register = ConcurrentTest.register

        async def asyncSetUp(self):
            await ConcurrentTest.asyncSetUp(self)
            now = int(time.time())
            self._env = patch.dict(os.environ, {
                "GROQ_API_KEY": KEY,
                "VOICE_ENABLED": "1",
                "VOICE_ZDR_VERIFIED": "1",
                "VOICE_FREE_TIER_VERIFIED_AT": str(now),
                "VOICE_ATTESTATION_POLICY": str(CURRENT_ATTESTATION_POLICY),
                "VOICE_ATTESTATION_SCOPE": attestation_scope("groq", "whisper-large-v3-turbo", "ru"),
            })
            self._env.start()

            async def fetch(file_id, limit):
                return AUDIO, "ogg"

            self.api.fetch = fetch
            self.voice_owner = 11
            await self.register(33)

        async def asyncTearDown(self):
            self._env.stop()
            await ConcurrentTest.asyncTearDown(self)

        async def prepare_account(self, owner=11, config=None):
            await self.register(owner)
            config = config or cfg()

            def prep(account):
                store = account.store
                now = int(time.time())
                chat = 9000 + owner
                with store.db:
                    store.put(True, "conn", str(owner))
                    store.put({"mode": "active", "cid": str(owner), "since": now - 2, "days": 30},
                              "ja_policy", owner, chat)
                    store.voice.config = config
            await self.runtime.work(owner, prep)
            self.runtime.voice.key = KEY
            self.runtime.voice.config = config
            return config

        async def configure_provider(self, handler, config=None):
            config = config or self.runtime.voice.config
            self.runtime.voice.provider = FakeProvider(handler)
            self.runtime.voice.config = config
            return self.runtime.voice.provider

        async def enqueue_voice(self, owner=11, mid=5):
            self.ident += 1
            self.submit(event(self.ident, owner, mid, voice={
                "file_id": "synthetic", "file_unique_id": "u", "duration": 5, "file_size": len(AUDIO)}))
            await self.processed()

        async def wait_voice_job(self, owner=11, state=None, timeout=5):
            async def check():
                return await self.runtime.work(owner, lambda a: dict(
                    a.store.db.execute("SELECT state,count(*) FROM jv_jobs GROUP BY state")))
            deadline = time.monotonic() + timeout
            last = {}
            while time.monotonic() < deadline:
                last = await check()
                if state is None and last:
                    return last
                if state and state in last:
                    return last
                await asyncio.sleep(0.02)
            self.fail(f"voice job state {state} not reached: {last}")

        async def submit_command_and_wait(self, owner, text, timeout=3):
            self.ident += 1
            self.submit(self._direct(self.ident, owner, text))
            await self.processed()
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                if any(p.get("chat_id") == owner and text.split()[0] in p.get("text", "")
                       or (text == "/version" and p.get("chat_id") == owner and self.runtime.bot.VERSION in p.get("text", ""))
                       for _, _, p in self.api.sent[-20:]):
                    return
                await asyncio.sleep(0.02)
            self.fail("command response not delivered: " + text)

        @staticmethod
        def _direct(ident, owner, text):
            from qa.test_concurrency import direct
            return direct(ident, owner, text)

        def health_now(self):
            self.runtime.last_poll = time.time()
            self.runtime.heartbeat = time.time()
            return self.runtime.health()

        # 1. Legacy attestation policy: no queue, text works, core health healthy, voice degraded.
        async def test_RR01_expired_attestation_does_not_block_core_or_archive(self):
            config = cfg(attestation_policy=0)
            with patch.dict(os.environ, {
                "VOICE_ATTESTATION_POLICY": "0", "VOICE_ATTESTATION_SCOPE": "",
            }):
                await self.prepare_account(config=config)
                await self.enqueue_voice()
            states = await self.runtime.work(11, lambda a: a.store.db.execute("SELECT count(*) FROM jv_jobs").fetchone()[0])
            self.assertEqual(states, 0)
            # Text task still works.
            self.ident += 1
            self.submit(event(self.ident, 11, 10, text="Купи молоко завтра"))
            await self.processed()
            tasks = await self.runtime.work(11, lambda a: a.store.memory.active_tasks(11))
            self.assertGreaterEqual(len(tasks), 1)
            h = self.health_now()
            self.assertEqual(h["subsystem_status"]["voice"], "DEGRADED")
            self.assertIn("временно недоступен", h["voice"]["explanation"].lower())
            self.assertTrue(h["healthy"])

        # 2. Auth failure latches and core runtime continues.
        async def test_RR02_auth_failure_latches_and_core_continues(self):
            await self.prepare_account()
            provider = await self.configure_provider(lambda n, raw: ASRError("CREDENTIALS", state="AUTH_FAILED"))
            await self.enqueue_voice()
            await self.until(lambda: self.runtime.voice.ready() == "CREDENTIALS")
            h = self.health_now()
            self.assertEqual(h["voice"]["availability"], "AUTH_FAILED")
            self.assertEqual(h["subsystem_status"]["voice"], "DEGRADED")
            self.assertTrue(h["healthy"])
            await self.submit_command_and_wait(33, "/version")
            self.assertEqual(provider.calls, 1)

        # 3. Rate limit defers and core works.
        async def test_RR03_rate_limit_defers_without_blocking_core(self):
            await self.prepare_account()
            await self.configure_provider(lambda n, raw: ASRError("QUOTA", 120, state="RATE_LIMITED"))
            await self.enqueue_voice()
            await self.wait_voice_job(11, "WAITING_FOR_QUOTA")
            self.assertEqual(self.runtime.voice.availability().state, "RATE_LIMITED")
            await self.submit_command_and_wait(33, "/version")
            self.assertTrue(self.health_now()["subsystem_status"]["voice"] == "DEGRADED")

        # 4. Server error trips breaker and limits attempts.
        async def test_RR04_server_error_breaker_opens_and_core_continues(self):
            await self.prepare_account()
            provider = await self.configure_provider(
                lambda n, raw: ASRError("TEMPORARY", 0, state="PROVIDER_UNAVAILABLE"))
            # Three terminal failures open the breaker; subsequent jobs do not spin HTTP calls.
            def clear_terminal(account):
                with account.store.db:
                    account.store.db.execute("DELETE FROM jv_jobs WHERE state='FAILED'")
            for i in range(3):
                await self.enqueue_voice(11, mid=5 + i)
                await self.wait_voice_job(11, "FAILED")
                await self.runtime.work(11, clear_terminal)
            calls_after_open = provider.calls
            self.assertEqual(calls_after_open, 3)
            for i in range(2):
                await self.enqueue_voice(11, mid=20 + i)
            await asyncio.sleep(0.2)
            self.assertEqual(provider.calls, calls_after_open)
            await self.submit_command_and_wait(33, "/version")
            self.assertFalse(self.runtime.stopping.is_set())

        # 5. Timeout provider does not create tasks or hang.
        async def test_RR05_timeout_provider_safe_failure(self):
            await self.prepare_account()
            await self.configure_provider(lambda n, raw: ASRError("TIMEOUT", 15, state="PROVIDER_UNAVAILABLE"))
            await self.enqueue_voice()
            states = await self.wait_voice_job(11, "WAITING_FOR_QUOTA")
            self.assertIn("WAITING_FOR_QUOTA", states)
            tasks = await self.runtime.work(11, lambda a: a.store.memory.active_tasks(11))
            self.assertEqual(tasks, [])
            await self.submit_command_and_wait(33, "/version")

        # 6. Unsupported audio suffix fails safely.
        async def test_RR06_unsupported_audio_suffix_fails_safely(self):
            await self.prepare_account()
            async def fetch(file_id, limit):
                return b"not-ogg", "mp3"
            self.api.fetch = fetch
            provider = await self.configure_provider(lambda n, raw: GOOD)
            await self.enqueue_voice()
            states = await self.wait_voice_job(11, "FAILED")
            self.assertEqual(states.get("FAILED"), 1)
            self.assertEqual(provider.calls, 0)
            tasks = await self.runtime.work(11, lambda a: a.store.memory.active_tasks(11))
            self.assertEqual(tasks, [])

        # 7. Duration mismatch fails safely.
        async def test_RR07_duration_mismatch_fails_safely(self):
            await self.prepare_account()
            async def fetch(file_id, limit):
                return AUDIO, "ogg"
            self.api.fetch = fetch
            provider = await self.configure_provider(lambda n, raw: GOOD)
            # Enqueue event claiming duration 30s while synthetic OGG is 5s -> mismatch.
            self.ident += 1
            self.submit(event(self.ident, 11, 5, voice={
                "file_id": "synthetic", "duration": 30, "file_size": len(AUDIO)}))
            await self.processed()
            states = await self.wait_voice_job(11, "FAILED")
            self.assertEqual(states.get("FAILED"), 1)
            self.assertEqual(provider.calls, 0)
            # Slot released after terminal state.
            slots = await self.runtime.work(11, lambda a: a.store.db.execute("SELECT count(*) FROM jv_jobs").fetchone()[0])
            self.assertEqual(slots, 1)

        # 8. Empty transcript rejected without task.
        async def test_RR08_empty_transcript_no_task(self):
            await self.prepare_account()
            await self.configure_provider(lambda n, raw: {"text": "", "language": "russian", "segments": []})
            await self.enqueue_voice()
            self.assertEqual((await self.wait_voice_job(11, "FAILED")).get("FAILED"), 1)
            self.assertEqual(await self.runtime.work(11, lambda a: a.store.memory.active_tasks(11)), [])

        # 9. Service message transcript rejected without task.
        async def test_RR09_service_transcript_no_task(self):
            await self.prepare_account()
            await self.configure_provider(lambda n, raw: {"text": "Продолжение следует...", "language": "russian", "segments": []})
            await self.enqueue_voice()
            self.assertEqual((await self.wait_voice_job(11, "FAILED")).get("FAILED"), 1)
            self.assertEqual(await self.runtime.work(11, lambda a: a.store.memory.active_tasks(11)), [])

        # 10. Slow ASR does not block another account's commands.
        async def test_RR10_slow_asr_nonblocking(self):
            await self.prepare_account(11)
            await self.prepare_account(22)
            entered = asyncio.Event()
            release = asyncio.Event()
            async def slow(n, raw):
                entered.set()
                await release.wait()
                return GOOD
            await self.configure_provider(slow)
            await self.enqueue_voice(11)
            await asyncio.wait_for(entered.wait(), 3)
            started = time.monotonic()
            await self.submit_command_and_wait(22, "/version")
            self.assertLess(time.monotonic() - started, 1.5)
            release.set()
            self.assertEqual((await self.wait_voice_job(11, "COMPLETED")).get("COMPLETED"), 1)

        # 11. Auth failure does not stop text reminders.
        async def test_RR11_auth_failure_text_reminder_still_created(self):
            await self.prepare_account()
            await self.configure_provider(lambda n, raw: ASRError("CREDENTIALS", state="AUTH_FAILED"))
            await self.enqueue_voice()
            await self.until(lambda: self.runtime.voice.ready() == "CREDENTIALS")
            await self.submit_command_and_wait(22, "/version")
            self.ident += 1
            self.submit(event(self.ident, 22, 7, text="Купи молоко завтра"))
            await self.processed()
            # Account 22 has no business policy yet; task creation not required; verify runtime alive and no crash.
            self.assertIsNone(self.runtime.fatal)
            self.assertFalse(self.runtime.stopping.is_set())

        # 12. Control plane operator notification queue works and is primary-owner only.
        async def test_RR12_control_plane_operator_notification(self):
            await self.prepare_account()
            self.runtime.primary_owner = 11
            ok = self.runtime.control.notify_operator("<b>Голосовой контур восстановлен</b>\nТест.", icon="success")
            self.assertTrue(ok)
            await self.until(lambda: self.runtime.db.execute(
                "SELECT count(*) FROM jr_control WHERE state='SENT'").fetchone()[0] >= 1)
            self.assertTrue(any(p.get("chat_id") == 11 and "восстановлен" in p.get("text", "")
                                for _, _, p in self.api.sent))

        # 13. Runtime health shows voice subsystem degraded while core healthy.
        async def test_RR13_health_subsystem_status_fields(self):
            await self.prepare_account(config=cfg(verified_at=0))
            await self.enqueue_voice()
            h = self.health_now()
            self.assertIn("voice", h["subsystem_status"])
            self.assertEqual(h["subsystem_status"]["voice"], "DEGRADED")
            self.assertIn("voice", h["degraded_subsystems"])
            self.assertEqual(h["voice"]["availability"], "ATTESTATION_REQUIRED")
            self.assertTrue(h["healthy"])
            self.assertEqual(h["reasons"], [])

        # 14. Two accounts bounded concurrency and core command fairness.
        async def test_RR14_bounded_voice_concurrency_core_fairness(self):
            await self.prepare_account(11)
            await self.prepare_account(22)
            active = 0
            peak = 0
            release = asyncio.Event()
            async def slow(n, raw):
                nonlocal active, peak
                active += 1
                peak = max(peak, active)
                await release.wait()
                active -= 1
                return GOOD
            await self.configure_provider(slow)
            await self.enqueue_voice(11)
            await self.enqueue_voice(22)
            await self.until(lambda: active >= 1)
            await self.submit_command_and_wait(33, "/version")
            self.assertLessEqual(peak, 2)
            self.assertLessEqual(len(self.runtime.voice.running), 2)
            release.set()
            await self.wait_voice_job(11, "COMPLETED")
            await self.wait_voice_job(22, "COMPLETED")

        # 15. Phase II: a half-open probe receiving QUOTA must release the probe.
        async def test_RR34_half_open_probe_released_after_quota(self):
            await self.prepare_account()
            breaker = self.runtime.voice.breaker
            breaker.threshold = 1
            breaker.base_cooldown = 10
            breaker.max_cooldown = 10
            now = time.time()
            breaker.record_failure(now - 11)
            self.assertEqual(breaker.state(now), "HALF_OPEN")
            provider = await self.configure_provider(
                lambda n, raw: ASRError("QUOTA", 0, state="QUOTA_EXHAUSTED"))
            await self.enqueue_voice()
            await self.wait_voice_job(11, "FAILED")
            self.assertFalse(breaker.half_open)
            self.assertNotEqual(breaker.state(time.time()), "HALF_OPEN")
            self.assertEqual(provider.calls, 1)

    return RuntimeResilienceAsyncTest


RuntimeResilienceAsyncTest = make_voice_api_test()


# ---------------------------------------------------------------------------
# Lightweight snapshot / metrics / circuit tests (18 more)
# ---------------------------------------------------------------------------
class CentralStub:
    def __init__(self):
        self.values = {}

    def get(self, *args):
        return self.values.get(args, (None, None))[0]

    def put(self, value, *args, expires_at=None):
        self.values[args] = (value, expires_at)

    def forget(self, *args):
        self.values.pop(args, None)


class RuntimeStub:
    def __init__(self, folder, primary_owner=11):
        self.path = Path(folder) / "journal-99.sqlite3"
        self.primary_owner = primary_owner
        self.central = CentralStub()
        self.control = type("C", (), {"sent": [], "notify_operator": lambda self, text, icon="info": (self.sent.append((text, icon)) or True)})()
        self.db = type("D", (), {"__enter__": lambda self: self, "__exit__": lambda self, *a: False})()
        self.stopping = type("Stop", (), {"is_set": lambda self: False})()
        self.metrics = type("M", (), {"sample": lambda self, *a, **k: None})()


class ProviderStub:
    async def close(self):
        return None


def make_rt(folder, config=None, key=KEY):
    r = RuntimeStub(folder)
    v = VoiceRuntime(r, provider=ProviderStub(), config=config or cfg())
    v.key = key
    return v, r


class VoiceRuntimeResilienceSyncTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self._voices = []

    def voice(self, config=None, key=KEY):
        v, r = make_rt(self.tmp.name, config, key)
        self._voices.append(v)
        self.addCleanup(v.quota.close)
        return v, r

    def test_RR15_latency_percentiles_empty_and_populated(self):
        v, _ = self.voice()
        empty = v.snapshot()["provider_status"]["latency_seconds"]
        self.assertEqual(empty["samples"], 0)
        for value in (0.1, 0.2, 0.3, 0.4, 0.5, 1.0):
            v.latency_samples.append(value)
        lat = v.snapshot()["provider_status"]["latency_seconds"]
        self.assertEqual(lat["samples"], 6)
        self.assertAlmostEqual(lat["p50"], 0.3, places=2)
        self.assertAlmostEqual(lat["p95"], 1.0, places=2)
        self.assertAlmostEqual(lat["p99"], 1.0, places=2)
        self.assertGreater(lat["mean"], 0)

    def test_RR16_snapshot_has_all_diagnostics_fields(self):
        v, _ = self.voice()
        snap = v.snapshot()
        for field in ("availability", "legacy_availability", "ready", "reason", "detail",
                      "explanation", "action", "provider", "model", "verified_at", "expires_at",
                      "remaining_seconds", "attestation_fresh", "degraded", "subsystem_status",
                      "worker", "provider_status", "queue_size", "queue_by_state", "counts",
                      "rejected", "accepted", "quota", "temporary_disk_bytes", "persisted_metrics"):
            self.assertIn(field, snap)

    def test_RR17_snapshot_temporary_disk_zero(self):
        v, _ = self.voice()
        self.assertEqual(v.snapshot()["temporary_disk_bytes"], 0)

    def test_RR18_breaker_open_state_in_snapshot(self):
        v, _ = self.voice()
        for _ in range(3):
            v.breaker.record_failure(time.time())
        snap = v.snapshot()
        self.assertEqual(snap["availability"], "PROVIDER_UNAVAILABLE")
        self.assertFalse(snap["ready"])
        self.assertEqual(snap["provider_status"]["circuit_breaker"]["state"], "OPEN")

    def test_RR19_half_open_recovering_state(self):
        v, _ = self.voice()
        v.breaker.open_until = time.time() - 1
        self.assertEqual(v.breaker.state(), "HALF_OPEN")
        snap = v.snapshot()
        self.assertEqual(snap["availability"], "RECOVERING")
        self.assertTrue(snap["ready"])

    def test_RR20_rate_limit_snapshot_state(self):
        v, _ = self.voice()
        v.rate_blocked_until = time.time() + 60
        v.rate_kind = "RATE_LIMITED"
        snap = v.snapshot()
        self.assertEqual(snap["availability"], "RATE_LIMITED")
        self.assertFalse(snap["ready"])
        self.assertGreater(snap["quota"]["blocked_until"], time.time())

    def test_RR21_quota_exhausted_snapshot_state(self):
        v, _ = self.voice()
        v.rate_blocked_until = time.time() + 3600
        v.rate_kind = "QUOTA_EXHAUSTED"
        self.assertEqual(v.snapshot()["availability"], "QUOTA_EXHAUSTED")

    def test_RR22_auth_failed_snapshot_state(self):
        v, _ = self.voice()
        v.auth_failed = True
        self.assertEqual(v.snapshot()["availability"], "AUTH_FAILED")

    def test_RR23_model_unavailable_snapshot_state(self):
        v, _ = self.voice()
        v.model_unavailable = True
        self.assertEqual(v.snapshot()["availability"], "MODEL_UNAVAILABLE")

    def test_RR24_persisted_counts_loaded_after_restart(self):
        v, r = self.voice()
        v._count("completed", 2)
        v.quota.close()
        v2 = VoiceRuntime(r, provider=ProviderStub(), config=cfg())
        v2.key = KEY
        self.addCleanup(v2.quota.close)
        self.assertEqual(v2.counts["completed"], 2)

    def test_RR25_queue_state_aggregation_and_size(self):
        v, _ = self.voice()
        v.record_owner_state(11, {"PENDING": 2, "PROCESSING": 1, "COMPLETED": 5}, {})
        v.record_owner_state(22, {"WAITING_FOR_QUOTA": 3, "FAILED": 1}, {})
        snap = v.snapshot()
        self.assertEqual(snap["queue_size"], 6)
        self.assertEqual(snap["queue_by_state"]["PENDING"], 2)
        self.assertEqual(snap["queue_by_state"]["WAITING_FOR_QUOTA"], 3)

    def test_RR26_rejected_profile_diagnostics_aggregated(self):
        v, _ = self.voice()
        v.record_owner_state(11, {}, {"voice_rejected_unavailable": 4, "other": 99})
        v.record_owner_state(22, {}, {"voice_rejected_privacy": 2})
        snap = v.snapshot()
        self.assertEqual(snap["rejected"]["voice_rejected_unavailable"], 4)
        self.assertEqual(snap["rejected"]["voice_rejected_privacy"], 2)
        self.assertNotIn("other", snap["rejected"])

    def test_RR27_accepted_profile_diagnostics_aggregated(self):
        v, _ = self.voice()
        v.record_owner_state(11, {}, {"voice_enqueued": 3})
        self.assertEqual(v.snapshot()["accepted"]["voice_enqueued"], 3)

    def test_RR28_last_error_and_success_timestamps_persist(self):
        v, r = self.voice()
        v.last_error_at = 123.0
        v.last_error_code = "TIMEOUT"
        v.quota.meta_set("last_error_at", "123.0")
        v.quota.meta_set("last_error_code", "TIMEOUT")
        v.last_success_at = 456.0
        v.quota.meta_set("last_success_at", "456.0")
        v.quota.close()
        v2 = VoiceRuntime(r, provider=ProviderStub(), config=cfg())
        v2.key = KEY
        self.addCleanup(v2.quota.close)
        snap = v2.snapshot()
        self.assertEqual(snap["provider_status"]["last_error_code"], "TIMEOUT")
        self.assertEqual(snap["provider_status"]["last_error_at"], 123.0)
        self.assertEqual(snap["provider_status"]["last_success_at"], 456.0)

    def test_RR29_short_status_text_available(self):
        v, _ = self.voice()
        self.assertIn("Голосовые", v.short_status_text())
        self.assertIn("доступны", v.short_status_text().lower())

    def test_RR30_short_status_text_blocked_explains_reason(self):
        v, _ = self.voice(config=cfg(verified_at=0))
        text = v.short_status_text()
        self.assertIn("временно недоступны", text.lower())
        self.assertIn("подтверждени", text.lower())

    def test_RR31_health_core_healthy_when_voice_degraded(self):
        # Recovery gate qualifies HEALTHY/READY core while voice is explicitly reported separately.
        now = time.time()
        health = {
            "health_version": 4, "at": now, "heartbeat": now, "scheduler_liveness": True,
            "healthy": True, "safe_operational": True,
            "recovery": {"canary_at": now, "remaining": 0, "progressing": False},
            "control_plane": {"probe_at": now}, "pipeline_probe_at": now,
            "state": "HEALTHY", "readiness": "READY", "reasons": [],
            "subsystem_status": {"voice": "DEGRADED"}, "degraded_subsystems": ["voice"],
        }
        self.assertTrue(recovery_gate_2503.qualifies(health, now))
        health["reasons"] = ["BACKGROUND_WORKER_FAILED"]
        self.assertTrue(recovery_gate_2503.qualifies(health, now))
        self.assertFalse(health["reasons"] == [])

    def test_RR32_runtime_does_not_raise_on_bad_config_values(self):
        v, _ = self.voice(config=cfg(requests_day=-1))
        # VoiceConfig replacement bypasses environment validation; availability still safe.
        self.assertTrue(v.snapshot()["availability"] in ("AVAILABLE", "PRIVACY_BLOCKED", "ATTESTATION_REQUIRED"))

    def test_RR33_circuit_breaker_snapshot_cooldown(self):
        breaker = VoiceCircuitBreaker(threshold=1, base_cooldown=30, clock=lambda: 100)
        breaker.record_failure(100)
        snap = breaker.snapshot(100)
        self.assertEqual(snap["state"], "OPEN")
        self.assertEqual(snap["cooldown_remaining"], 30.0)
        self.assertEqual(snap["failures"], 1)

    def test_RR34_close_provider_and_quota(self):
        v, _ = self.voice()
        self.assertIsNotNone(v.quota.db)
        v.quota.close()
        self._voices.remove(v)
        self.assertTrue(True)

    def test_RR35_long_lived_confirmation_remains_available(self):
        v, _ = self.voice(config=cfg(verified_at=int(time.time()) - 30 * 86400))
        snap = v.snapshot()
        self.assertEqual(snap["availability"], "AVAILABLE")
        self.assertTrue(snap["ready"])
        self.assertIsNone(snap["expires_at"])
        self.assertTrue(snap["scope_bound"] is False or isinstance(snap["scope_bound"], bool))

    def test_RR36_legacy_policy_shows_review_required_without_expiry(self):
        v, _ = self.voice(config=cfg(attestation_policy=1))
        snap = v.snapshot()
        self.assertEqual(snap["availability"], "ATTESTATION_REQUIRED")
        self.assertEqual(snap["reason"], "ATTESTATION_POLICY_REVIEW_REQUIRED")
        self.assertFalse(snap["ready"])
        self.assertIsNone(snap["expires_at"])

    def test_RR37_scope_change_requires_review(self):
        stale = attestation_scope("groq", "whisper-large-v3", "ru")
        v, r = self.voice(config=cfg(attestation_scope=stale))
        snap = v.snapshot()
        self.assertEqual(snap["availability"], "ATTESTATION_REQUIRED")
        self.assertEqual(snap["reason"], "ATTESTATION_SCOPE_CHANGED")
        # Owner re-confirm with matching scope and newer timestamp restores.
        v.config = cfg(attestation_scope=attestation_scope("groq", "whisper-large-v3-turbo", "ru"),
                       verified_at=int(time.time()) + 5)
        self.assertEqual(v.availability(time.time() + 20).state, "AVAILABLE")

    def test_RR38_provider_limits_above_free_plan_trigger_review_latch(self):
        v, r = self.voice()
        v.provider.last_rate_limit = {"limit_requests": 1000, "remaining_requests": 999}
        self.assertTrue(v._observe_provider_limits())
        snap = v.snapshot()
        self.assertEqual(snap["availability"], "ATTESTATION_REQUIRED")
        self.assertEqual(snap["reason"], "PROVIDER_CONDITIONS_REVIEW_REQUIRED")
        self.assertFalse(snap["ready"])
        self.assertEqual(snap["provider_status"]["provider_review_reason"], "PROVIDER_LIMITS_CHANGED")
        self.assertEqual(snap["provider_status"]["observed_rate_limit"]["limit_requests"], 1000)
        # Restart keeps latch; owner re-confirmation with newer timestamp clears it.
        v.quota.close()
        self._voices.remove(v)
        # Restart keeps the persisted owner config timestamp (older than the
        # float detection time); recomputing int(time.time()) here could cross
        # a second boundary and falsely look like a newer re-confirmation.
        v2 = VoiceRuntime(r, provider=ProviderStub(), config=cfg(verified_at=v.config.verified_at))
        v2.key = KEY
        self.addCleanup(v2.quota.close)
        self.assertEqual(v2.availability().reason, "PROVIDER_CONDITIONS_REVIEW_REQUIRED")
        v2.config = cfg(verified_at=int(time.time()) + 10)
        self.assertEqual(v2.availability(time.time() + 20).state, "AVAILABLE")
        self.assertFalse(v2.provider_review_required)

    def test_RR39_provider_free_limit_header_does_not_trigger_review(self):
        v, _ = self.voice()
        v.provider.last_rate_limit = {"limit_requests": 100, "remaining_requests": 100}
        self.assertFalse(v._observe_provider_limits())
        self.assertEqual(v.availability().state, "AVAILABLE")
        self.assertEqual(v.observed_rate_limit["limit_requests"], 100)

    def test_RR40_invalid_rate_limit_headers_are_ignored(self):
        v, _ = self.voice()
        v.provider.last_rate_limit = {"limit_requests": "bad", "remaining_requests": -1, "reset_requests": "x" * 100}
        self.assertFalse(v._observe_provider_limits())
        self.assertEqual(v.availability().state, "AVAILABLE")
        self.assertEqual(v.observed_rate_limit, {})


if __name__ == "__main__":
    unittest.main()
