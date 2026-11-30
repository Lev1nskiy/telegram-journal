"""Groq HTTP mock + real encrypted SQLite and controlled runtime; no live ASR."""

import asyncio
from dataclasses import replace
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import httpx
import qa.test_intelligent_memory as fixture
import qa.test_concurrency as concurrent
from voice_asr import (
    VoiceConfig,
    GroqASRProvider,
    ASRError,
    FreeTierQuotaManager,
    transcript_quality,
    ogg_duration,
)
from voice_runtime import VoiceRuntime

AUDIO = (Path(__file__).parent / "fixtures/voice/silence.ogg").read_bytes()


def config():
    return replace(
        VoiceConfig(), enabled=True, verified_at=int(time.time()), zdr_verified=True
    )


def result(text="Купи молоко завтра"):
    return {
        "text": text,
        "language": "russian",
        "segments": [
            {
                "start": 0,
                "end": 3,
                "no_speech_prob": 0.01,
                "avg_logprob": -0.1,
                "compression_ratio": 1.1,
            }
        ],
    }


class ProviderTest(unittest.IsolatedAsyncioTestCase):
    async def provider(self, handler):
        p = GroqASRProvider(
            "fixture-placeholder", config(), httpx.MockTransport(handler)
        )
        self.addAsyncCleanup(p.close)
        return p

    async def test_multipart_ogg_ru_only_no_identifiers_or_prompt(self):
        async def request(r):
            body = await r.aread()
            self.assertEqual(
                str(r.url), "https://api.groq.com/openai/v1/audio/transcriptions"
            )
            for field in (
                b'name="language"\r\n\r\nru',
                b'name="response_format"\r\n\r\nverbose_json',
                b'name="temperature"\r\n\r\n0',
                b'filename="audio.ogg"',
                b"OggS",
            ):
                self.assertIn(field, body)
            for field in (
                b'name="url"',
                b'name="prompt"',
                b"business_connection_id",
                b"chat_id",
                b"bot-token",
            ):
                self.assertNotIn(field, body)
            return httpx.Response(200, json=result())

        p = await self.provider(request)
        self.assertEqual((await p.transcribe(AUDIO))["language"], "russian")

    async def test_missing_key_and_free_tier_attestation_prevent_network(self):
        for c, key in (
            (VoiceConfig(), ""),
            (config(), ""),
            (replace(config(), verified_at=0), "fixture-placeholder"),
            (replace(config(), provider="other"), "fixture-placeholder"),
        ):

            async def blocked(r):
                self.fail("No request allowed")

            p = GroqASRProvider(key, c, httpx.MockTransport(blocked))
            self.addAsyncCleanup(p.close)
            with self.assertRaises(ASRError):
                await p.transcribe(AUDIO)

    async def test_auth_429_5xx_and_rejected_sanitized(self):
        for status, code in (
            (401, "CREDENTIALS"),
            (403, "CREDENTIALS"),
            (429, "QUOTA"),
            (503, "TEMPORARY"),
            (400, "REJECTED"),
        ):

            async def handler(r):
                return httpx.Response(
                    status, headers={"Retry-After": "12"}, text="PRIVATE RESPONSE"
                )

            p = await self.provider(handler)
            with self.assertRaises(ASRError) as e:
                await p.transcribe(AUDIO)
            self.assertEqual(e.exception.code, code)
            self.assertNotIn("PRIVATE", str(e.exception))

    async def test_timeout_and_invalid_response(self):
        async def timeout(r):
            raise httpx.ReadTimeout("sensitive url", request=r)

        p = await self.provider(timeout)
        with self.assertRaises(ASRError) as e:
            await p.transcribe(AUDIO)
        self.assertEqual(str(e.exception), "TIMEOUT")
        p = await self.provider(lambda r: httpx.Response(200, text="not json"))
        with self.assertRaises(ASRError):
            await p.transcribe(AUDIO)

    async def test_response_bound_and_no_redirects(self):
        p = await self.provider(
            lambda r: httpx.Response(302, headers={"Location": "https://example.com"})
        )
        with self.assertRaises(ASRError):
            await p.transcribe(AUDIO)
        p = await self.provider(lambda r: httpx.Response(200, content=b"x" * 1_000_001))
        with self.assertRaises(ASRError):
            await p.transcribe(AUDIO)


class QuotaTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "quota.sqlite3"

    def quota(self, **changes):
        q = FreeTierQuotaManager(self.path, replace(config(), **changes))
        self.addCleanup(q.close)
        return q

    def test_minute_day_and_restart_conservative_short_rounding(self):
        q = self.quota(requests_minute=2, requests_day=3)
        self.assertTrue(q.reserve(1, 100)[0])
        self.assertTrue(q.reserve(1, 100)[0])
        self.assertFalse(q.reserve(1, 101)[0])
        q2 = self.quota(requests_minute=2, requests_day=3)
        self.assertTrue(q2.reserve(1, 161)[0])
        self.assertFalse(q2.reserve(1, 222)[0])
        self.assertEqual(
            q.db.execute("SELECT sum(seconds) FROM vq_reservations").fetchone()[0], 30
        )

    def test_hourly_and_daily_audio_windows(self):
        q = self.quota(hourly_audio_limit=20, daily_audio_limit=30)
        self.assertTrue(q.reserve(15, 100)[0])
        self.assertFalse(q.reserve(15, 101)[0])
        self.assertTrue(q.reserve(15, 3701)[0])
        self.assertFalse(q.reserve(10, 7302)[0])

    def test_unknown_failures_are_not_refunded_and_clock_cannot_rewind(self):
        q = self.quota(requests_minute=1)
        self.assertTrue(q.reserve(3, 100)[0])
        self.assertFalse(q.reserve(3, 1)[0])
        q.block(200)
        self.assertFalse(q.reserve(3, 170)[0])

    def test_parallel_atomic_reservations(self):
        q = self.quota(requests_minute=3)
        accepted = []

        def work():
            local = FreeTierQuotaManager(self.path, q.config)
            try:
                accepted.append(local.reserve(1, 100)[0])
            finally:
                local.close()

        threads = [threading.Thread(target=work) for _ in range(12)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sum(accepted), 3)

    def test_global_slots_and_no_duration_overflow(self):
        q = self.quota(global_queue=1)
        self.assertTrue(q.slot(b"a", 200, 100))
        self.assertFalse(q.slot(b"b", 200, 100))
        q.release(b"a")
        self.assertTrue(q.slot(b"b", 200, 100))
        self.assertFalse(q.reserve(float("nan"), 100)[0])
        self.assertFalse(q.reserve(301, 100)[0])


class QualityTest(unittest.TestCase):
    def test_good_missing_empty_language_noise_and_hallucination(self):
        self.assertEqual(transcript_quality(result(), 5)[1], "GOOD")
        self.assertEqual(
            transcript_quality({"text": "Передай документы"}, 5)[1],
            "NEEDS_CONFIRMATION",
        )
        for value in (
            {"text": ""},
            {"text": "Turn on the light", "language": "english"},
            result("да " * 30),
            {"text": "Спасибо", "segments": [{"no_speech_prob": 0.99}]},
        ):
            self.assertIsNone(transcript_quality(value, 5)[0])

    def test_anomalous_and_nonfinite_metrics(self):
        for field, value in (
            ("avg_logprob", -3),
            ("compression_ratio", 5),
            ("no_speech_prob", float("nan")),
            ("end", 100),
        ):
            v = result()
            v["segments"][0][field] = value
            self.assertIsNone(transcript_quality(v, 5)[0])

    def test_real_ogg_opus_framing_duration(self):
        self.assertAlmostEqual(ogg_duration(AUDIO), 5, places=2)
        self.assertIsNone(ogg_duration(b"OggSgarbage"))
        self.assertIsNone(ogg_duration(AUDIO[:-8]))
        self.assertIsNone(ogg_duration(AUDIO + AUDIO))


class VoiceProfileTest(unittest.TestCase):
    setUp = fixture.MemoryTest.setUp
    open = fixture.MemoryTest.open
    send = fixture.MemoryTest.send
    command = fixture.MemoryTest.command
    jobs = fixture.MemoryTest.jobs
    clear = fixture.MemoryTest.clear
    tasks = fixture.MemoryTest.tasks

    def prepare(self):
        self.env = patch.dict("os.environ", {"GROQ_API_KEY": "fixture-placeholder"})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.voice = self.store.voice
        self.voice.config = replace(config(), verified_at=self.now)
        with self.store.db:
            self.store.put({"at": self.now - 1, "cid": "abc"}, "voice_owner", 11, 22)
            self.store.put(
                {"at": self.now - 1, "cid": "abc", "mid": 0}, "voice_peer", 11, 22
            )

    def voice_event(self, mid=1, sender=22, **extra):
        self.send(
            None,
            mid=mid,
            sender=sender,
            voice={
                "file_id": "synthetic-file",
                "file_unique_id": "synthetic",
                "duration": 5,
                "file_size": len(AUDIO),
            },
            **extra,
        )

    def claim(self):
        with self.store.db:
            return self.voice.claim(self.now)

    def test_no_external_permission_no_jobs_then_allowed_voice(self):
        self.voice_event()
        self.assertIsNone(self.claim_without_setup())
        self.prepare()
        self.voice_event(mid=2)
        job = self.claim()
        self.assertIsNotNone(job)
        self.assertNotIn(
            b"synthetic-file",
            self.store.db.execute("SELECT data FROM jv_jobs").fetchone()[0],
        )

    def claim_without_setup(self):
        with self.store.db:
            return self.store.voice.claim(self.now)

    def test_peer_consent_author_boundary_protected_ephemeral(self):
        self.prepare()
        self.store.forget("voice_peer", 11, 22)
        self.voice_event()
        self.assertIsNone(self.claim())
        self.send("/voice_allow", mid=3)
        self.voice_event(mid=2)
        self.assertIsNone(self.claim())
        for i, extra in enumerate(
            (
                {"has_protected_content": True},
                {"ttl_seconds": 10},
                {"forward_origin": {"type": "user"}},
            )
        ):
            self.voice_event(mid=10 + i, **extra)
        self.assertIsNone(self.claim())
        self.voice_event(mid=20)
        self.assertIsNotNone(self.claim())

    def test_success_same_memory_source_and_dedup(self):
        self.prepare()
        self.voice_event()
        key, data, _ = self.claim()
        with self.store.db:
            self.voice.complete(key, data, "Купи молоко завтра", "GOOD", self.now)
        self.assertEqual(len(self.tasks()), 1)
        self.assertEqual(self.tasks()[0]["source_type"], "voice")
        self.assertIn("голосовое", self.jobs()[-1][1]["text"])
        self.voice_event()
        self.assertIsNone(self.claim())
        self.assertNotIn(
            "Купи",
            str(
                self.store.unpack(
                    self.store.db.execute("SELECT data FROM jv_jobs").fetchone()[0]
                )
            ),
        )

    def test_low_confidence_only_silent_candidate_and_conversation_none(self):
        self.prepare()
        self.voice_event()
        key, data, _ = self.claim()
        with self.store.db:
            self.voice.complete(
                key, data, "Передай документы", "NEEDS_CONFIRMATION", self.now
            )
        self.assertEqual(self.tasks()[0]["status"], "NEEDS_CONFIRMATION")
        self.assertEqual(self.jobs(), [])

    def test_revoke_or_source_delete_cancels_inflight(self):
        self.prepare()
        self.voice_event()
        key, data, _ = self.claim()
        self.send("/voice_revoke", mid=2)
        with self.store.db:
            self.voice.complete(key, data, "Купи молоко", "GOOD", self.now)
        self.assertEqual(self.tasks(), [])
        self.prepare()
        self.voice_event(mid=4)
        job = self.claim()
        self.assertIsNotNone(job)
        self.send(None, kind="deleted_business_messages", message_ids=[4])
        with self.store.db:
            self.voice.complete(job[0], job[1], "Купи молоко", "GOOD", self.now)
        self.assertEqual(self.tasks(), [])

    def test_multimodal_delayed_transcript_uses_original_time(self):
        self.prepare()
        self.voice_event()
        key, data, _ = self.claim()
        self.now += 20
        self.send("Завтра", mid=2)
        self.send("До пяти вечера", mid=3)
        with self.store.db:
            self.voice.complete(key, data, "Подготовь презентацию", "GOOD", self.now)
        [task] = self.tasks()
        self.assertEqual(task["status"], "SCHEDULED")
        self.assertEqual(task["temporal"]["precision"], "deadline")

    def test_restart_reclaims_lease_no_history_import_and_isolation(self):
        self.prepare()
        self.voice_event()
        key, data, _ = self.claim()
        self.account.close()
        self.now += 181
        self.open()
        self.voice = self.store.voice
        self.voice.config = replace(config(), verified_at=self.now)
        job = self.claim()
        self.assertIsNotNone(job)
        self.assertNotEqual(data["lease_id"], job[1]["lease_id"])
        self.assertFalse(self.voice.valid(key, data, self.now))
        self.assertEqual(self.memory.rows(33), [])

    def test_original_timestamp_relative_deadline_and_owner_role(self):
        self.prepare()
        self.voice_event(sender=11)
        key, data, _ = self.claim()
        original = self.now
        self.now += 30
        with self.store.db:
            self.voice.complete(
                key, data, "Напомни купить молоко через час", "GOOD", self.now
            )
        self.assertEqual(self.tasks()[0]["due"], original + 3600)
        self.assertEqual(self.tasks()[0]["source_message_time"], original)
        self.assertEqual(self.tasks()[0]["source_author_id"], 11)


class VoiceConcurrencyTest(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = concurrent.ConcurrentTest.asyncSetUp
    asyncTearDown = concurrent.ConcurrentTest.asyncTearDown
    key_for = concurrent.ConcurrentTest.key_for
    submit = concurrent.ConcurrentTest.submit
    until = concurrent.ConcurrentTest.until
    processed = concurrent.ConcurrentTest.processed
    register = concurrent.ConcurrentTest.register

    async def test_slow_asr_does_not_block_other_account_commands_or_text(self):
        await self.register(11)
        await self.register(22)
        self.runtime.voice.key = "fixture-placeholder"
        self.runtime.voice.config = config()
        gate = asyncio.Event()
        entered = asyncio.Event()

        class Provider:
            async def transcribe(s, raw):
                entered.set()
                await gate.wait()
                return result("Купи молоко завтра")

            async def close(s):
                pass

        await self.runtime.voice.provider.close()
        self.runtime.voice.provider = Provider()

        async def fetch(fid, limit):
            return AUDIO, "ogg"

        self.api.fetch = fetch

        def prep(account):
            s = account.store
            now = int(time.time())
            chat = 9011
            with s.db:
                s.put(True, "conn", "11")
                s.put(
                    {"mode": "active", "cid": "11", "since": now - 2, "days": 30},
                    "ja_policy",
                    11,
                    chat,
                )
                s.put(now - 2, "memory_enabled", 11, chat)
                s.put({"at": now - 2, "cid": "11"}, "voice_owner", 11, chat)
                s.put({"at": now - 2, "cid": "11", "mid": 0}, "voice_peer", 11, chat)
                s.voice.config = config()
                m = {
                    "message_id": 5,
                    "date": now,
                    "chat": {"id": chat, "type": "private"},
                    "from": {"id": chat},
                    "business_connection_id": "11",
                    "voice": {
                        "file_id": "synthetic",
                        "duration": 5,
                        "file_size": len(AUDIO),
                    },
                }
                with patch.dict("os.environ", {"GROQ_API_KEY": "fixture-placeholder"}):
                    s.voice.observe(11, "business_message", m, now)

        await self.runtime.work(11, prep)
        try:
            await asyncio.wait_for(entered.wait(), 3)
            self.ident += 1
            start = time.monotonic()
            self.submit(concurrent.direct(self.ident, 22, "/version"))
            await self.processed()
            await self.until(
                lambda: any(
                    v[1] == "sendMessage"
                    and v[2].get("chat_id") == 22
                    and "2.4.5" in v[2].get("text", "")
                    for v in self.api.sent
                )
            )
            self.assertLess(time.monotonic() - start, 1.5)
            self.assertFalse(gate.is_set())
            # Text Memory, its actual due scheduler and real export lane keep progressing.
            self.ident += 1
            self.submit(
                concurrent.event(
                    self.ident, 22, 10, text="Подготовь документ через минуту"
                )
            )
            await self.processed()

            def advance(account):
                with account.store.db:
                    [item] = account.store.memory.rows(22)
                    item["due"] = int(time.time()) + 1
                    account.store.memory.write(item)
                    account.store.memory.projection(22)

            await self.runtime.work(22, advance)
            self.runtime.maintenance_after[22] = 0
            await self.until(
                lambda: any(
                    p.get("chat_id") == 22
                    and p.get("text", "").startswith("⏰ Напоминание\n")
                    for _, _, p in self.api.sent
                )
            )
            self.ident += 1
            self.submit(concurrent.direct(self.ident, 22, "/archive_export 9022"))
            await self.processed()
            await self.until(
                lambda: any(
                    method == "sendDocument" and p.get("chat_id") == 22
                    for _, method, p in self.api.sent
                )
            )
            self.assertFalse(gate.is_set())
        finally:
            gate.set()

    async def enqueue_synthetic_voice(self, owner=11):
        def prep(account):
            s = account.store
            now = int(time.time())
            chat = 9000 + owner
            cid = str(owner)
            with s.db:
                s.put(True, "conn", cid)
                s.put(
                    {"mode": "active", "cid": cid, "since": now - 2, "days": 30},
                    "ja_policy",
                    owner,
                    chat,
                )
                s.put(now - 2, "memory_enabled", owner, chat)
                s.put({"at": now - 2, "cid": cid}, "voice_owner", owner, chat)
                s.put({"at": now - 2, "cid": cid, "mid": 0}, "voice_peer", owner, chat)
                s.voice.config = config()
                m = {
                    "message_id": 5,
                    "date": now,
                    "chat": {"id": chat, "type": "private"},
                    "from": {"id": chat},
                    "business_connection_id": cid,
                    "voice": {
                        "file_id": "synthetic",
                        "duration": 5,
                        "file_size": len(AUDIO),
                    },
                }
                with patch.dict("os.environ", {"GROQ_API_KEY": "fixture-placeholder"}):
                    s.voice.observe(owner, "business_message", m, now)

        await self.runtime.work(owner, prep)

    async def configure_provider(self, provider):
        self.runtime.voice.key = "fixture-placeholder"
        self.runtime.voice.config = config()
        await self.runtime.voice.provider.close()
        self.runtime.voice.provider = provider

        async def fetch(fid, limit):
            return AUDIO, "ogg"

        self.api.fetch = fetch

    async def test_real_voice_lane_429_waits_and_counts_reservation(self):
        await self.register(11)

        class Provider:
            async def transcribe(s, raw):
                raise ASRError("QUOTA", 120)

            async def close(s):
                pass

        await self.configure_provider(Provider())
        await self.enqueue_synthetic_voice()
        await self.until(lambda: self.runtime.voice.counts["failed_attempts"] >= 1)
        state = await self.runtime.work(
            11, lambda a: a.store.db.execute("SELECT state FROM jv_jobs").fetchone()[0]
        )
        self.assertEqual(state, "WAITING_FOR_QUOTA")
        self.assertEqual(
            self.runtime.voice.quota.snapshot()["reserved_requests_day"], 1
        )
        self.assertFalse(self.runtime.voice.quota.reserve(5)[0])

    async def test_invalid_key_disables_voice_without_disabling_journal(self):
        await self.register(11)
        await self.register(22)

        class Provider:
            async def transcribe(s, raw):
                raise ASRError("CREDENTIALS")

            async def close(s):
                pass

        await self.configure_provider(Provider())
        await self.enqueue_synthetic_voice()
        await self.until(lambda: self.runtime.voice.ready() == "CREDENTIALS")
        self.ident += 1
        self.submit(concurrent.direct(self.ident, 22, "/version"))
        await self.processed()
        await self.until(
            lambda: any(
                p.get("chat_id") == 22 and "2.4.5" in p.get("text", "")
                for _, _, p in self.api.sent
            )
        )

    async def test_two_accounts_have_bounded_simultaneous_voice_requests(self):
        await self.register(11)
        await self.register(22)
        gate = asyncio.Event()
        active = []

        class Provider:
            async def transcribe(s, raw):
                active.append(1)
                await gate.wait()
                return result()

            async def close(s):
                pass

        await self.configure_provider(Provider())
        try:
            await self.enqueue_synthetic_voice(11)
            await self.enqueue_synthetic_voice(22)
            await self.until(lambda: len(active) == 2)
            self.assertLessEqual(len(self.runtime.voice.running), 2)
        finally:
            gate.set()


class VoiceLifecycleExtraTest(unittest.TestCase):
    setUp = fixture.MemoryTest.setUp
    open = fixture.MemoryTest.open
    send = fixture.MemoryTest.send
    command = fixture.MemoryTest.command
    jobs = fixture.MemoryTest.jobs
    clear = fixture.MemoryTest.clear
    tasks = fixture.MemoryTest.tasks
    prepare = VoiceProfileTest.prepare
    voice_event = VoiceProfileTest.voice_event
    claim = VoiceProfileTest.claim

    def test_voice_uncertainty_does_not_create_task_or_notification(self):
        self.prepare()
        self.voice_event()
        key, data, _ = self.claim()
        with self.store.db:
            self.voice.complete(key, data, "Фиг знает, подумаю потом", "GOOD", self.now)
        self.assertEqual(self.tasks(), [])
        self.assertEqual(self.jobs(), [])

    def test_no_due_update_from_uncertain_transcript(self):
        self.send("Подготовь отчет завтра в 18:00")
        before = self.tasks()
        self.clear()
        self.prepare()
        self.voice_event(mid=3)
        key, data, _ = self.claim()
        with self.store.db:
            self.voice.complete(key, data, "В пятницу", "NEEDS_CONFIRMATION", self.now)
        self.assertEqual(self.tasks(), before)
        self.assertEqual(self.jobs(), [])

    def test_expiry_and_memory_off_remove_pending_audio_identifiers(self):
        self.prepare()
        self.voice_event()
        self.assertIsNotNone(self.claim())
        self.now += 3601
        with self.store.db:
            self.voice.cleanup(self.now)
        self.assertEqual(
            self.store.db.execute("SELECT count(*) FROM jv_jobs").fetchone()[0], 0
        )

    def test_multiple_voice_actions_delete_all_from_one_source(self):
        self.prepare()
        self.voice_event()
        key, data, _ = self.claim()
        with self.store.db:
            self.voice.complete(
                key,
                data,
                "Забери документы завтра; позвони преподавателю; отправь презентацию вечером",
                "GOOD",
                self.now,
            )
        self.assertEqual(len(self.tasks()), 3)
        self.send(None, kind="deleted_business_messages", message_ids=[1])
        self.assertEqual(self.tasks(), [])


class VoicePrivacyTriggerTest(unittest.TestCase):
    setUp = fixture.MemoryTest.setUp
    open = fixture.MemoryTest.open
    send = fixture.MemoryTest.send
    command = fixture.MemoryTest.command
    jobs = fixture.MemoryTest.jobs
    clear = fixture.MemoryTest.clear
    tasks = fixture.MemoryTest.tasks
    prepare = VoiceProfileTest.prepare
    voice_event = VoiceProfileTest.voice_event
    claim = VoiceProfileTest.claim

    def test_legacy_memory_off_cleans_pending_voice_without_new_python_handler(self):
        self.prepare()
        self.voice_event()
        from journal_memory import LegacyMemory

        with self.store.db:
            LegacyMemory.disable(self.memory, 11, 22)
        self.assertEqual(
            self.store.db.execute("SELECT count(*) FROM jv_jobs").fetchone()[0], 0
        )


class MoreQualityTest(unittest.TestCase):
    def test_malformed_quality_is_rejected_without_exception(self):
        for value in (None, [], {"text": "Передай документы", "language": 42}):
            self.assertIsNone(transcript_quality(value, 5)[0])

    def test_bounded_long_transcript_sentence_segmentation(self):
        from memory_multitask import clauses

        text = (
            "Мы обсуждали историю проекта довольно подробно. " * 30
        ) + "Подготовь документы завтра."
        # More than 12 sentences is deliberately rejected rather than truncating meaning.
        self.assertEqual(clauses(text), [])
        text = ("Описание " * 80 + ". ") * 3 + "Подготовь документы завтра."
        self.assertGreater(len(clauses(text)), 1)


class VoiceCommandTest(unittest.TestCase):
    setUp = fixture.MemoryTest.setUp
    open = fixture.MemoryTest.open
    send = fixture.MemoryTest.send
    command = fixture.MemoryTest.command
    jobs = fixture.MemoryTest.jobs
    clear = fixture.MemoryTest.clear
    tasks = fixture.MemoryTest.tasks
    prepare = VoiceProfileTest.prepare
    voice_event = VoiceProfileTest.voice_event
    claim = VoiceProfileTest.claim

    def test_registry_dispatch_voice_commands_and_own_status(self):
        self.prepare()
        self.voice_event()
        self.command("/voice_status")
        self.assertIn("Ваши задания", self.jobs()[-1][1]["text"])
        self.assertIn("PENDING: 1", self.jobs()[-1][1]["text"])
        self.command("/voice_off 22")
        self.assertIsNone(self.claim())
        self.now += 1
        self.command("/voice_on 22")
        self.assertEqual(self.store.get("voice_owner", 11, 22)["cid"], "abc")
