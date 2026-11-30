"""Synthetic Ogg inspection -> HTTPX mock (100 ms) -> quality -> encrypted Memory.

Timings are controlled-emulator measurements, not real Groq speed or WER.
"""

import asyncio, json, os, resource, subprocess, sys, tempfile, time
from pathlib import Path
from dataclasses import replace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import httpx
from cryptography.fernet import Fernet
import bot_22_experimental as bot
from voice_asr import (
    VoiceConfig,
    GroqASRProvider,
    FreeTierQuotaManager,
    transcript_quality,
    ogg_duration,
)


async def main():
    rows = []
    with tempfile.TemporaryDirectory() as f:
        root = Path(f)
        key = Fernet.generate_key()
        account = bot.open_profile(root / "profile.sqlite3", key)
        s = account.store
        now = int(time.time())
        c = replace(VoiceConfig(), enabled=True, verified_at=now, zdr_verified=True)
        s.voice.config = c
        with s.db:
            s.put(11, "owner")
            s.put(True, "conn", "synthetic")
            s.put(
                {"mode": "active", "cid": "synthetic", "since": now - 2, "days": 30},
                "ja_policy",
                11,
                22,
            )
            s.put(now - 2, "memory_enabled", 11, 22)
            s.put({"at": now - 2, "cid": "synthetic"}, "voice_owner", 11, 22)
            s.put({"at": now - 2, "cid": "synthetic", "mid": 0}, "voice_peer", 11, 22)
        index = 0

        async def handler(request):
            await asyncio.sleep(0.1)
            return httpx.Response(
                200,
                json={
                    "text": f"Подготовь документ номер {index} через час",
                    "language": "russian",
                    "segments": [
                        {
                            "start": 0,
                            "end": 2,
                            "no_speech_prob": 0.01,
                            "avg_logprob": -0.1,
                            "compression_ratio": 1.1,
                        }
                    ],
                },
            )

        provider = GroqASRProvider(
            "fixture-placeholder", c, httpx.MockTransport(handler)
        )
        q = FreeTierQuotaManager(root / "quota.sqlite3", c)
        try:
            for index, duration in enumerate((5, 15, 30, 60, 180, 300), 1):
                p = root / "input.ogg"
                subprocess.run(
                    [
                        "ffmpeg",
                        "-v",
                        "error",
                        "-f",
                        "lavfi",
                        "-i",
                        "anullsrc=r=48000:cl=mono",
                        "-t",
                        str(duration),
                        "-c:a",
                        "libopus",
                        "-y",
                        str(p),
                    ],
                    check=True,
                )
                started = time.perf_counter()
                cpu = time.process_time()
                raw = p.read_bytes()
                actual = ogg_duration(raw)
                prep = time.perf_counter() - started
                stamp = int(time.time())
                m = {
                    "business_connection_id": "synthetic",
                    "chat": {"id": 22, "type": "private"},
                    "from": {"id": 22},
                    "message_id": index,
                    "date": stamp,
                    "voice": {
                        "file_id": "synthetic",
                        "duration": duration,
                        "file_size": len(raw),
                    },
                }
                with (
                    patch.dict(os.environ, {"GROQ_API_KEY": "fixture-placeholder"}),
                    s.db,
                ):
                    s.voice.observe(11, "business_message", m, stamp)
                    job = s.voice.claim(stamp)
                if not job:
                    raise AssertionError("Voice job not admitted")
                assert q.reserve(actual)[0]
                network = time.perf_counter()
                response = await provider.transcribe(raw)
                request = time.perf_counter() - network
                text, quality = transcript_quality(response, duration)
                nlp = time.perf_counter()
                with s.db:
                    s.voice.complete(job[0], job[1], text, quality, int(time.time()))
                created = time.perf_counter() - nlp
                rows.append(
                    {
                        "duration": duration,
                        "bytes": len(raw),
                        "preparation_seconds": prep,
                        "httpx_mock_seconds": request,
                        "quality_memory_sqlite_seconds": created,
                        "end_to_end_seconds": time.perf_counter() - started,
                        "cpu_seconds": time.process_time() - cpu,
                        "tasks": len(s.memory.rows(11)),
                        "peak_rss_mib": resource.getrusage(
                            resource.RUSAGE_SELF
                        ).ru_maxrss
                        / 1024,
                    }
                )
        finally:
            await provider.close()
            q.close()
            account.close()
    output = {
        "mock_only": True,
        "audio_is_silence_control": True,
        "mock_delay_seconds": 0.1,
        "actual_cloud_wer": None,
        "actual_cloud_cer": None,
        "rows": rows,
    }
    (
        Path(__file__).resolve().parents[1] / "nlp/v2/voice-emulator-benchmark.json"
    ).write_text(json.dumps(output, indent=2) + "\n")
    print(json.dumps(output, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
