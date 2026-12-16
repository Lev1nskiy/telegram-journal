"""Automated voice-quality checks for Telegram Journal 2.5.6.1 RC.

Exercises the real voice pipeline with synthetic GOOD transcripts and the real
OGG duration fixture: transcript quality gates, normalization, text/voice
decision parity, task/executor/deadline quality, clarifications, silent
low-confidence candidates, dedupe, replay and isolation.  Real Groq ASR
acoustic quality on live voice recordings is NOT_VERIFIED in this environment
(no external provider consent/key or real user recordings).
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
import argparse
import json
import os
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if os.name == "nt":
    from qa.local_qa_2511 import windows_import_compat
    windows_import_compat()

from qa.benchmark_reminders_256 import RuntimeFixture
from voice_asr import transcript_quality, ogg_duration
from voice_normalize import normalize_transcript
from reminders_engine import decide

ZONE = "Europe/Moscow"
BASE = int(datetime(2027, 5, 5, 9, 0, 0, tzinfo=ZoneInfo(ZONE)).timestamp())
AUDIO = (ROOT / "qa" / "fixtures" / "voice" / "silence.ogg").read_bytes()


def result(text="Купи молоко завтра", **changes):
    value = {
        "text": text, "language": "russian",
        "segments": [{
            "start": 0, "end": 3, "no_speech_prob": 0.01,
            "avg_logprob": -0.1, "compression_ratio": 1.1,
        }],
    }
    value.update(changes)
    return value


def check_asr_quality():
    checks = {}
    checks["good_transcript"] = transcript_quality(result(), 5)[1] == "GOOD"
    checks["missing_confidence_needs_confirmation"] = (
        transcript_quality({"text": "Передай документы"}, 5)[1] == "NEEDS_CONFIRMATION")
    checks["non_russian_rejected"] = transcript_quality(
        {"text": "Turn on the light", "language": "english"}, 5)[0] is None
    checks["hallucination_loop_rejected"] = transcript_quality(
        result("да " * 30), 5)[0] is None
    checks["empty_rejected"] = transcript_quality({"text": ""}, 5)[0] is None
    bad = result()
    bad["segments"][0]["no_speech_prob"] = 0.99
    checks["silence_rejected"] = transcript_quality(bad, 5)[0] is None
    anomalous = result()
    anomalous["segments"][0]["compression_ratio"] = 5
    checks["anomalous_metric_rejected"] = transcript_quality(anomalous, 5)[0] is None
    duration = ogg_duration(AUDIO)
    checks["real_ogg_fixture_duration"] = duration is not None and 4.5 <= duration <= 5.5
    checks["corrupt_ogg_rejected"] = ogg_duration(b"OggSgarbage") is None
    return checks


def check_normalization():
    checks = {}
    from memory_multitask import clauses
    cases = [
        ("  Эм\t эм,  позвони врачу. ", "Эм, позвони врачу."),
        ("Купи молоко\r\nПроверь сервер", "Купи молоко\nПроверь сервер"),
        ("Скажи «ну ну». Не сегодня, а завтра.\r\nПопроси Машу купить 2 кг хлеба.",
         "Скажи «ну ну». Не сегодня, а завтра.\nПопроси Машу купить 2 кг хлеба."),
    ]
    checks["normalize_cases"] = all(normalize_transcript(a) == b for a, b in cases)
    long_text = "Купи молоко завтра. " * 400
    normalized = normalize_transcript(long_text)
    checks["long_text_safe"] = normalized.startswith("Купи молоко завтра.") and clauses(normalized) == []
    checks["no_control_chars"] = all(ch in "\n\t " or ch.isprintable() for ch in normalized)
    return checks


def check_voice_tasks():
    positives = [
        ("Скинь отчёт по проекту завтра", "peer", "OWNER", "CREATE_TASK", "day"),
        ("Проверь сервер через час", "peer", "OWNER", "CREATE_TASK", "exact"),
        ("Напомни мне завтра позвонить в сервис", "peer", "OWNER", "CREATE_TASK", "day"),
        ("Можешь в пятницу отправить документы?", "peer", "OWNER", "CREATE_TASK", "day"),
        ("Я завтра отправлю договор аренды", "owner", "OWNER", "CREATE_TASK", "day"),
        ("Завтра в 15:00 оплачу счёт за интернет", "owner", "OWNER", "CREATE_TASK", "exact"),
        ("Пожалуйста, завтра до обеда подготовь презентацию", "peer", "OWNER", "CREATE_TASK", "approximate"),
        ("Не забудь в понедельник подписать акт", "peer", "OWNER", "CREATE_TASK", "day"),
        ("Через два часа загрузи таблицу", "peer", "OWNER", "CREATE_TASK", "exact"),
        ("Я не забуду до вечера сверить смету", "owner", "OWNER", "CREATE_TASK", "deadline"),
        ("Сможешь к пятнице оформить страховку?", "peer", "OWNER", "CREATE_TASK", "day"),
        ("Завтра утром нужно забрать посылку", "peer", "UNKNOWN", "DEFER_DECISION", "approximate"),
    ]
    negatives = [
        "Привет, как дела?", "Вчера отправил отчёт, всё готово",
        "Он сказал, что завтра всё отправит", "Да, щас, размечтался",
        "Кот уронил кружку", "Может, завтра получится",
        "Ты уже глянул отчёт?", "Надо бы обновить резюме",
    ]
    fixture = RuntimeFixture(now=BASE)
    checks = {"positives_total": len(positives), "positives_passed": 0,
              "negatives_total": len(negatives), "negatives_passed": 0,
              "parity_checks": 0, "parity_passed": 0, "errors": []}
    try:
        for index, (text, role, expected_executor, expected_decision, expected_precision) in enumerate(positives):
            chat = fixture.new_chat()
            try:
                fixture.send_voice_text(chat, text, role, mid=1)
                tasks = fixture.tasks(chat)
                voice_decision = decide(text, role, BASE, ZONE, source_type="voice")
                text_decision = decide(text, role, BASE, ZONE, source_type="text")
                checks["parity_checks"] += 1
                parity = (voice_decision.decision == text_decision.decision
                          and voice_decision.executor == text_decision.executor
                          and voice_decision.temporal.due == text_decision.temporal.due)
                if parity:
                    checks["parity_passed"] += 1
                ok = (
                    voice_decision.decision == expected_decision
                    and voice_decision.executor == expected_executor
                    and voice_decision.temporal.precision == expected_precision
                    and (len(tasks) == 1 if expected_decision == "CREATE_TASK" else
                         len(tasks) == 1 and tasks[0]["status"] == "NEEDS_CONFIRMATION")
                    and (not tasks or tasks[0].get("source_type") == "voice")
                )
                if ok:
                    checks["positives_passed"] += 1
                else:
                    checks["errors"].append({"case": index, "text": text, "role": role,
                                             "decision": voice_decision.decision,
                                             "executor": voice_decision.executor,
                                             "precision": voice_decision.temporal.precision,
                                             "tasks": [(t.get("status"), t.get("executor"), t.get("source_type"))
                                                       for t in tasks]})
            except Exception as error:
                checks["errors"].append({"case": index, "error": type(error).__name__ + ": " + str(error)[:120]})
            fixture.reset_tasks()
        for index, text in enumerate(negatives):
            chat = fixture.new_chat()
            try:
                fixture.send_voice_text(chat, text, "peer", mid=1)
                tasks = fixture.tasks(chat)
                jobs_count = fixture.store.db.execute("SELECT count(*) FROM queue").fetchone()[0]
                if not tasks and jobs_count == 0:
                    checks["negatives_passed"] += 1
                else:
                    checks["errors"].append({"negative": index, "text": text,
                                             "tasks": len(tasks), "notifications": jobs_count})
            except Exception as error:
                checks["errors"].append({"negative": index,
                                         "error": type(error).__name__ + ": " + str(error)[:120]})
            fixture.reset_tasks()
    finally:
        fixture.close()
    checks["passed"] = (
        checks["positives_passed"] == len(positives)
        and checks["negatives_passed"] == len(negatives)
        and checks["parity_passed"] == checks["parity_checks"])
    return checks


def check_clarifications_and_edge_cases():
    checks = {}
    # text task -> voice refinement
    fixture = RuntimeFixture(now=BASE)
    try:
        chat = fixture.new_chat()
        fixture.send(chat, "Завтра в 10:00 отправь отчёт по проекту", "peer", mid=1, stamp=BASE)
        fixture.send_voice_text(chat, "Давай лучше в пятницу в 16:00", "peer", mid=2, stamp=BASE + 1)
        tasks = fixture.tasks(chat)
        due = datetime.fromtimestamp(tasks[0]["due"], ZoneInfo(ZONE)) if tasks and tasks[0].get("due") else None
        checks["text_then_voice_refinement"] = (
            len(tasks) == 1 and due is not None and due.weekday() == 4
            and due.hour == 16 and due.minute == 0 and tasks[0]["status"] == "SCHEDULED")
    finally:
        fixture.close()
    fixture = RuntimeFixture(now=BASE)
    try:
        chat = fixture.new_chat()
        fixture.send_voice_text(chat, "Отправь документы", "peer", mid=1)
        fixture.send(chat, "Только завтра в 15:00", "peer", mid=2, stamp=BASE + 1)
        tasks = fixture.tasks(chat)
        due = datetime.fromtimestamp(tasks[0]["due"], ZoneInfo(ZONE)) if tasks and tasks[0].get("due") else None
        expected_day = datetime.fromtimestamp(BASE, ZoneInfo(ZONE)).date() + timedelta(days=1)
        checks["voice_then_text_refinement"] = (
            len(tasks) == 1 and due is not None and due.date() == expected_day
            and due.hour == 15 and tasks[0].get("source_type") == "voice")
    finally:
        fixture.close()
    # low-confidence transcript is silent candidate, no notification
    fixture = RuntimeFixture(now=BASE)
    try:
        chat = fixture.new_chat()
        os.environ.setdefault("GROQ_API_KEY", "fixture-placeholder")
        from voice_asr import VoiceConfig
        fixture.store.voice.config = replace(VoiceConfig(), enabled=True,
                                             verified_at=BASE, zdr_verified=True)
        payload = {
            "message_id": 1, "business_connection_id": "abc", "date": BASE,
            "from": {"id": chat}, "chat": {"id": chat, "type": "private", "first_name": "Тест"},
            "voice": {"file_id": "synthetic", "file_unique_id": "synthetic", "duration": 5, "file_size": 1024},
        }
        with fixture.store.db:
            fixture.bot.handle(fixture.store, {"business_message": payload}, None, None, received_at=BASE)
        with fixture.store.db:
            job = fixture.store.voice.claim(BASE + 1)
        assert job is not None
        with fixture.store.db:
            ok = fixture.store.voice.complete(job[0], job[1], "Передай документы", "NEEDS_CONFIRMATION", BASE + 1)
        tasks = fixture.tasks(chat)
        jobs_count = fixture.store.db.execute("SELECT count(*) FROM queue").fetchone()[0]
        checks["low_confidence_silent_candidate"] = (
            ok and len(tasks) == 1 and tasks[0]["status"] == "NEEDS_CONFIRMATION" and jobs_count == 0)
    finally:
        fixture.close()
    # replay/dedupe voice + same source through text path
    fixture = RuntimeFixture(now=BASE)
    try:
        chat = fixture.new_chat()
        fixture.send_voice_text(chat, "Купи молоко завтра", "peer", mid=1)
        fixture.send(chat, "Купи молоко завтра", "peer", mid=1, stamp=BASE)
        tasks = fixture.tasks(chat)
        checks["voice_replay_dedupe"] = len(tasks) == 1 and tasks[0].get("source_type") == "voice"
    finally:
        fixture.close()
    # isolation: another owner sees nothing
    fixture = RuntimeFixture(now=BASE)
    try:
        chat = fixture.new_chat()
        fixture.send_voice_text(chat, "Купи молоко завтра", "peer", mid=1)
        checks["profile_isolation"] = (len(fixture.store.memory.rows(11, chat)) == 1
                                       and fixture.store.memory.rows(999) == []
                                       and fixture.store.memory.get_task(999, fixture.tasks(chat)[0]["id"]) is None)
    finally:
        fixture.close()
    checks["all_passed"] = all(v for k, v in checks.items() if k != "all_passed")
    return checks


def run():
    quality = check_asr_quality()
    normalization = check_normalization()
    tasks = check_voice_tasks()
    edge = check_clarifications_and_edge_cases()
    suites = {
        "asr_transcript_quality_gates": {**quality, "all_passed": all(quality.values())},
        "normalization": {**normalization, "all_passed": all(normalization.values())},
        "voice_task_quality": tasks,
        "clarifications_and_edge_cases": edge,
    }
    passed = all(s.get("all_passed", s.get("passed", False)) for s in suites.values())
    return {
        "format": 1,
        "release": "2.5.6.1 RC",
        "suite": "voice_quality_256",
        "synthetic_only": True,
        "scope": "Automated synthetic voice quality: transcript quality gates, OGG duration fixture, transcript normalization, text/voice decision parity, owner/peer executor and deadline accuracy, text<->voice clarifications, silent low-confidence candidate, replay dedupe and profile isolation. External Groq ASR acoustic/live Telegram voice quality is NOT_VERIFIED without owner provider consent/key and real recordings.",
        "limitations": [
            "No live Groq/external ASR calls; no real user voice recordings; acoustic accuracy and provider-specific failures remain in Live QA/NOT_VERIFIED.",
            "OGG framing/duration uses the synthetic silence.ogg fixture; real network/runtime behavior is covered by Linux lifecycle and Live QA.",
        ],
        "suites": suites,
        "passed": passed,
        "result": "PASS" if passed else "FAIL",
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = run()
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    raise SystemExit(not report["passed"])


if __name__ == "__main__":
    main()
