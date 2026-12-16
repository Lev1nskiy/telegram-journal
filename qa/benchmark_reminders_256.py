"""Synthetic benchmark for Reminders Intelligence 2.5.6 RC.

Evaluates the real Reminders Engine 2.0, temporal parser, real encrypted
profile handlers (Context/Refinements/Anti-spam/Cleanup) and voice pipeline
against qa/corpus256.  Output contains aggregate metrics and IDs only; no
production data is used.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
CORPUS = ROOT / "qa" / "corpus256"
SPLITS = ("development", "calibration", "validation", "held-out")
ZONE = "Europe/Moscow"
TZ = ZoneInfo(ZONE)
BASE_DT = datetime(2026, 12, 1, 10, 0, 0, tzinfo=TZ)
BASE_STAMP = int(BASE_DT.timestamp())


def load(name):
    path = CORPUS / name
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def binary_metrics(tp, fp, fn, tn):
    precision = tp / max(1, tp + fp)
    recall = tp / max(1, tp + fn)
    f1 = 2 * precision * recall / max(1e-15, precision + recall)
    return {
        "tp": tp, "fp": fp, "fn": fn, "tn": tn,
        "precision": round(precision, 6), "recall": round(recall, 6),
        "f1": round(f1, 6), "false_positive_rate": round(fp / max(1, fp + tn), 6),
        "sample": tp + fp + fn + tn,
    }


def evaluate_labeled(backend="engine"):
    rows = load("labeled.jsonl")
    from journal_nlp import classify
    from reminders_engine import decide

    results = []
    for row in rows:
        if backend == "engine":
            decision = decide(row["text"], row["role"], BASE_STAMP, ZONE,
                              source_type="text")
            pred_task = decision.decision == "CREATE_TASK"
            pred_label = {
                "CREATE_TASK": "task", "DEFER_DECISION": "defer", "IGNORE": "ignore",
            }.get(decision.decision, "other")
            reason = decision.reason_code
        else:
            result = classify(row["text"], row["role"])
            pred_task = result.decision == "create"
            pred_label = {"create": "task", "suggest": "defer", "ignore": "ignore"}.get(
                result.decision, "other")
            reason = result.reason
        expected_task = row["expected_task"]
        results.append({
            "id": row["id"], "split": row["split"], "category": row["category"],
            "text": row["text"], "role": row["role"], "reason": reason,
            "expected_task": expected_task, "pred_task": pred_task,
            "expected_label": row["expected_label"], "pred_label": pred_label,
            "match_label": pred_label == row["expected_label"],
        })

    def metrics(selected):
        tp = sum(r["expected_task"] and r["pred_task"] for r in selected)
        fp = sum((not r["expected_task"]) and r["pred_task"] for r in selected)
        fn = sum(r["expected_task"] and not r["pred_task"] for r in selected)
        tn = len(selected) - tp - fp - fn
        value = binary_metrics(tp, fp, fn, tn)
        deferred = [r for r in selected if r["category"] == "deferred_task"]
        value["deferred_recall"] = round(
            sum(r["pred_task"] for r in deferred) / max(1, len(deferred)), 6)
        value["decision_accuracy"] = round(
            sum(r["match_label"] for r in selected) / max(1, len(selected)), 6)
        casual = [r for r in selected if r["category"] in {
            "casual_negative", "greeting_wish_joke", "immediate_negative",
            "question_negative", "uncertain_quote_negative",
        }]
        casual_fp = sum(r["pred_task"] for r in casual)
        value["casual_fp_rate"] = round(casual_fp / max(1, len(casual)), 6)
        value["casual_fp_count"] = casual_fp
        value["casual_sample"] = len(casual)
        return value

    per_split = {split: metrics([r for r in results if r["split"] == split])
                 for split in SPLITS}
    held = per_split["held-out"]
    categories = {}
    for category in sorted({r["category"] for r in results}):
        selected = [r for r in results if r["category"] == category]
        tp = sum(r["expected_task"] and r["pred_task"] for r in selected)
        fp = sum((not r["expected_task"]) and r["pred_task"] for r in selected)
        fn = sum(r["expected_task"] and not r["pred_task"] for r in selected)
        tn = len(selected) - tp - fp - fn
        categories[category] = binary_metrics(tp, fp, fn, tn)
    return {
        "suite": "labeled",
        "backend": backend,
        "rows": len(rows),
        "per_split": per_split,
        "held_out": held,
        "categories": categories,
        "thresholds": {
            "precision_gte": 0.98, "deferred_recall_gte": 0.90,
            "casual_fp_rate_lte": 0.01,
        },
        "passed": (held["precision"] >= 0.98 and held["deferred_recall"] >= 0.90
                   and held["casual_fp_rate"] <= 0.01),
        "failed_ids": [r["id"] for r in results if not r["match_label"]][:80],
        "failed": [
            {"id": r["id"], "split": r["split"], "category": r["category"],
             "role": r["role"], "text": r["text"], "expected": r["expected_label"],
             "actual": r["pred_label"], "reason": r["reason"]}
            for r in results if not r["match_label"]
        ][:120],
    }


def evaluate_contrast():
    rows = load("contrast.jsonl")
    from reminders_engine import decide
    failures = []
    tp = fp = fn = tn = 0
    for row in rows:
        neg = decide(row["negative"]["text"], row["negative"]["role"], BASE_STAMP, ZONE)
        pos = decide(row["positive"]["text"], row["positive"]["role"], BASE_STAMP, ZONE)
        neg_ok = neg.decision == "IGNORE"
        pos_ok = pos.decision == "CREATE_TASK"
        if pos_ok:
            tp += 1
        else:
            fn += 1
        if neg_ok:
            tn += 1
        else:
            fp += 1
        if not (neg_ok and pos_ok):
            failures.append({
                "id": row["id"],
                "negative": neg.decision, "positive": pos.decision,
            })
    metrics = binary_metrics(tp, fp, fn, tn)
    accuracy = (tp + tn) / max(1, len(rows) * 2)
    return {
        "suite": "contrast_pairs", "rows": len(rows), "texts": len(rows) * 2,
        "accuracy": round(accuracy, 6), "metrics": metrics,
        "threshold": 0.98, "passed": accuracy >= 0.98,
        "failed": failures[:20],
    }


def evaluate_executor():
    rows = load("executor.jsonl")
    from reminders_engine import decide
    correct = 0
    per_class = {}
    failures = []
    for row in rows:
        decision = decide(row["text"], row["role"], BASE_STAMP, ZONE)
        ok = decision.executor == row["expected_executor"]
        correct += ok
        bucket = per_class.setdefault(row["expected_executor"], {"n": 0, "correct": 0})
        bucket["n"] += 1
        bucket["correct"] += ok
        if not ok and len(failures) < 20:
            failures.append({"id": row["id"], "expected": row["expected_executor"],
                             "actual": decision.executor})
    accuracy = correct / len(rows)
    return {
        "suite": "executor", "rows": len(rows), "tp": correct, "fp": 0,
        "fn": len(rows) - correct, "tn": 0,
        "accuracy": round(accuracy, 6), "per_class": per_class,
        "threshold": 0.97, "passed": accuracy >= 0.97, "failed": failures,
    }


def resolve_time_key(key):
    if key is None:
        return None
    if key.startswith("+"):
        return BASE_STAMP + int(key[1:])
    import calendar
    prefixes = ["TOMORROW", "TODAY", "DAY2", "FRI", "THU", "MONTH_END", "SUNDAY", "SAT", "SUN", "NEXT_MON", "NEXT_SUN"]
    prefix = next((p for p in prefixes if key == p or key.startswith(p + "_")), None)
    if prefix is None:
        raise ValueError("unknown key " + key)
    rest = key[len(prefix):].lstrip("_")
    if prefix == "TODAY":
        date = BASE_DT.date()
    elif prefix == "TOMORROW":
        date = BASE_DT.date() + timedelta(days=1)
    elif prefix == "DAY2":
        date = BASE_DT.date() + timedelta(days=2)
    elif prefix == "FRI":
        delta = (4 - BASE_DT.weekday()) % 7 or 7
        date = BASE_DT.date() + timedelta(days=delta)
    elif prefix == "THU":
        delta = (3 - BASE_DT.weekday()) % 7 or 7
        date = BASE_DT.date() + timedelta(days=delta)
    elif prefix == "MONTH_END":
        date = BASE_DT.date().replace(day=calendar.monthrange(BASE_DT.year, BASE_DT.month)[1])
    elif prefix == "SUNDAY":
        delta = (6 - BASE_DT.weekday()) % 7 or 7
        date = BASE_DT.date() + timedelta(days=delta)
    elif prefix == "SAT":
        delta = (5 - BASE_DT.weekday()) % 7 or 7
        date = BASE_DT.date() + timedelta(days=delta)
    elif prefix == "SUN":
        delta = (6 - BASE_DT.weekday()) % 7 or 7
        date = BASE_DT.date() + timedelta(days=delta)
    elif prefix == "NEXT_MON":
        date = BASE_DT.date() + timedelta(days=7 - BASE_DT.weekday())
    else:
        date = BASE_DT.date() + timedelta(days=7 - BASE_DT.weekday() + 6)
    if rest in ("", "12?"):
        hour, minute = 12, 0
    elif len(rest) == 4 and rest.isdigit():
        hour, minute = int(rest[:2]), int(rest[2:])
    else:
        hour, minute = int(rest.rstrip("?")), 0
    return int(datetime.combine(date, datetime.min.time(), TZ).replace(
        hour=hour, minute=minute).timestamp())


def evaluate_temporal():
    rows = load("temporal.jsonl")
    from journal_nlp import temporal
    correct = 0
    failures = []
    for row in rows:
        expected_due = resolve_time_key(row["expected_due_key"])
        expected_end = resolve_time_key(row["expected_end_key"])
        value = temporal(row["text"], row["stamp"], row["zone"])
        ok = (value.precision == row["expected_precision"]
              and value.due == expected_due and value.end == expected_end)
        correct += ok
        if not ok and len(failures) < 30:
            failures.append({
                "id": row["id"], "text": row["text"], "expected": [
                    row["expected_precision"], expected_due, expected_end],
                "actual": [value.precision, value.due, value.end, value.label],
            })
    accuracy = correct / len(rows)
    return {
        "suite": "temporal", "rows": len(rows), "tp": correct,
        "fp": 0, "fn": len(rows) - correct, "tn": 0,
        "accuracy": round(accuracy, 6), "threshold": 0.97,
        "passed": accuracy >= 0.97, "failed": failures,
    }


def norm_action(value):
    from journal_nlp import normalize
    text = normalize(value or "")
    text = re.sub(r"[^а-яa-z0-9 ]+", " ", text)
    return " ".join(text.split())


def evaluate_multitask():
    rows = load("multitask.jsonl")
    from reminders_engine import decide_many
    tp = fp = fn = 0
    exact = 0
    failures = []
    for row in rows:
        decisions = decide_many(row["text"], row["role"], BASE_STAMP, ZONE)
        actual = [norm_action(d.action) for d in decisions
                  if d.decision in ("CREATE_TASK", "DEFER_DECISION")]
        expected = [norm_action(v) for v in row["expected_actions"]]
        exp_set = set(expected)
        act_set = set(actual)
        local_tp = len(exp_set & act_set)
        local_fp = len(act_set - exp_set)
        local_fn = len(exp_set - act_set)
        tp += local_tp; fp += local_fp; fn += local_fn
        if actual == expected:
            exact += 1
        elif len(failures) < 20:
            failures.append({"id": row["id"], "text": row["text"],
                             "expected": expected, "actual": actual})
    precision = tp / max(1, tp + fp)
    recall = tp / max(1, tp + fn)
    f1 = 2 * precision * recall / max(1e-15, precision + recall)
    return {
        "suite": "multitask", "rows": len(rows),
        "tp": tp, "fp": fp, "fn": fn,
        "precision": round(precision, 6), "recall": round(recall, 6),
        "f1": round(f1, 6), "exact_rows": exact,
        "threshold": 0.95, "passed": f1 >= 0.95, "failed": failures,
    }


# --------------------------------------------------------------------------
# Real encrypted runtime scenarios
# --------------------------------------------------------------------------
class RuntimeFixture:
    def __init__(self, now=None):
        if now is None:
            now = int(time.time())
        if os.name == "nt":
            from qa.local_qa_2511 import windows_import_compat
            windows_import_compat()
        import bot_22_experimental as bot
        from cryptography.fernet import Fernet
        self.bot = bot
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "benchmark.sqlite3"
        self.key = Fernet.generate_key()
        self.account = bot.open_profile(self.path, self.key)
        self.store = self.account.store
        self.now = int(now)
        self.chat_counter = 800000
        with self.store.db:
            self.store.put(11, "owner")
            self.store.put(True, "conn", "abc")
        self.voice_ready = False

    def new_chat(self, policy=True):
        chat = self.chat_counter
        self.chat_counter += 1
        if policy:
            with self.store.db:
                self.store.put(
                    {"mode": "active", "cid": "abc", "since": 0, "days": 30},
                    "ja_policy", 11, chat,
                )
                self.store.put(0, "memory_enabled", 11, chat)
        return chat

    def send(self, chat, text, sender_role="peer", mid=1, stamp=None, **extra):
        stamp = self.now if stamp is None else int(stamp)
        sender = 11 if sender_role == "owner" else chat
        payload = {
            "message_id": mid,
            "business_connection_id": "abc",
            "date": stamp,
            "text": text,
            "from": {"id": sender},
            "chat": {"id": chat, "type": "private", "first_name": "Синтетика"},
            **extra,
        }
        with self.store.db:
            self.bot.handle(self.store, {"business_message": payload}, None, None,
                            received_at=stamp)
        return stamp

    def send_voice_text(self, chat, text, sender_role="peer", mid=1, stamp=None):
        """Run the real durable voice job completion with a synthetic GOOD transcript."""
        from dataclasses import replace
        from voice_asr import VoiceConfig
        stamp = self.now if stamp is None else int(stamp)
        sender = 11 if sender_role == "owner" else chat
        if (not self.voice_ready or not self.store.voice.config.enabled
                or self.store.voice.config.verified_at != self.now):
            os.environ.setdefault("GROQ_API_KEY", "fixture-placeholder")
            self.store.voice.config = replace(
                VoiceConfig(), enabled=True, verified_at=self.now, zdr_verified=True
            )
            self.voice_ready = True
        payload = {
            "message_id": mid,
            "business_connection_id": "abc",
            "date": stamp,
            "from": {"id": sender},
            "chat": {"id": chat, "type": "private", "first_name": "Синтетика"},
            "voice": {"file_id": "synthetic", "file_unique_id": "synthetic",
                      "duration": 5, "file_size": 1024},
        }
        with self.store.db:
            self.bot.handle(self.store, {"business_message": payload}, None, None,
                            received_at=stamp)
        with self.store.db:
            job = self.store.voice.claim(self.now + 10)
        if not job:
            raise AssertionError("voice job was not enqueued")
        key, data, _ = job
        with self.store.db:
            ok = self.store.voice.complete(key, data, text, "GOOD", self.now + 10)
        if not ok:
            raise AssertionError("voice completion rejected")

    def tasks(self, chat):
        return self.store.memory.rows(11, chat)

    def clear_queue(self):
        with self.store.db:
            self.store.db.execute("DELETE FROM queue")

    def reset_tasks(self):
        """Benchmark-only isolation between independent synthetic chats."""
        with self.store.db:
            self.store.db.execute("DELETE FROM queue")
            self.store.db.execute("DELETE FROM jm_tasks")
            self.store.forget("memory_pending", 11)

    def close(self):
        try:
            self.account.close()
        finally:
            self.tmp.cleanup()


def check_expected(tasks, expected, now):
    errors = []
    if len(tasks) != expected.get("count", len(tasks)):
        errors.append(f"count expected {expected.get('count')} got {len(tasks)}")
        return errors
    if not tasks:
        return errors
    task = tasks[0]
    if "status" in expected and task.get("status") != expected["status"]:
        errors.append(f"status expected {expected['status']} got {task.get('status')}")
    if "assignee" in expected and task.get("assignee") != expected["assignee"]:
        errors.append(f"assignee expected {expected['assignee']} got {task.get('assignee')}")
    if "body_contains" in expected and expected["body_contains"] not in task.get("body", ""):
        errors.append("body missing expected substring")
    if "due" in expected and expected["due"] is None and task.get("due") is not None:
        errors.append("due should be empty")
    if "due" in expected and expected["due"] is not None and task.get("due") != expected["due"]:
        errors.append("due mismatch")
    if "due_hm" in expected:
        due = task.get("due")
        if due is None:
            errors.append("due missing")
        else:
            local = datetime.fromtimestamp(due, TZ)
            if [local.hour, local.minute] != list(expected["due_hm"]):
                errors.append(f"due_hm got {local.hour}:{local.minute:02d}")
            if "day_offset" in expected:
                base_date = datetime.fromtimestamp(now, TZ).date()
                if local.date() != base_date + timedelta(days=expected["day_offset"]):
                    errors.append(f"day_offset got {local.date()}")
            if "weekday" in expected and local.weekday() != expected["weekday"]:
                errors.append(f"weekday got {local.weekday()}")
    if "relative_seconds" in expected:
        due = task.get("due")
        if due != now + expected["relative_seconds"]:
            errors.append(f"relative due mismatch got {due}")
    return errors


def run_dialog_suite(name, rows, use_voice=False):
    fixture = RuntimeFixture()
    passed = 0
    failures = []
    try:
        for index, row in enumerate(rows):
            chat = fixture.new_chat()
            last_stamp = fixture.now
            try:
                for pos, message in enumerate(row["messages"]):
                    stamp = fixture.now + pos
                    last_stamp = stamp
                    if message.get("sender") == "voice" or use_voice:
                        fixture.send_voice_text(chat, message["text"], "peer", mid=pos + 1, stamp=stamp)
                    else:
                        fixture.send(chat, message["text"], message["sender"], mid=pos + 1, stamp=stamp)
                tasks = fixture.tasks(chat)
                errors = check_expected(tasks, row.get("expected", {}), last_stamp)
            except Exception as error:
                errors = [type(error).__name__ + ": " + str(error)[:120]]
            fixture.reset_tasks()
            if errors:
                if len(failures) < 30:
                    failures.append({"id": row["id"], "errors": errors})
            else:
                passed += 1
        rows_n = len(rows)
        return {
            "suite": name, "rows": rows_n, "passed_rows": passed,
            "failed_rows": rows_n - passed,
            "accuracy": round(passed / max(1, rows_n), 6),
            "threshold": 0.95, "passed": passed / max(1, rows_n) >= 0.95,
            "tp": passed, "fp": rows_n - passed, "fn": 0, "tn": 0,
            "failed": failures,
        }
    finally:
        fixture.close()


def evaluate_scenarios():
    return run_dialog_suite("multi_message_scenarios", load("scenarios.jsonl"))


def evaluate_clarifications():
    return run_dialog_suite("clarifications", load("clarifications.jsonl"))


def evaluate_voice():
    rows = load("voice.jsonl")
    fixture = RuntimeFixture()
    from reminders_engine import decide
    passed = 0
    parity = 0
    failures = []
    try:
        for row in rows:
            chat = fixture.new_chat()
            try:
                fixture.send_voice_text(chat, row["text"], row["role"], mid=1)
                tasks = fixture.tasks(chat)
                actual = len(tasks) == 1
                expected = row["expected_task"]
                voice_decision = decide(row["text"], row["role"], fixture.now, ZONE,
                                        source_type="voice")
                text_decision = decide(row["text"], row["role"], fixture.now, ZONE,
                                       source_type="text")
                same = voice_decision.decision == text_decision.decision
                parity += same
                source_ok = (not tasks) or tasks[0].get("source_type") == "voice"
                if actual == expected and same and source_ok:
                    passed += 1
                else:
                    if len(failures) < 20:
                        failures.append({
                            "id": row["id"], "expected": expected, "actual": actual,
                            "parity": same, "decision": voice_decision.decision,
                        })
            except Exception as error:
                if len(failures) < 20:
                    failures.append({"id": row["id"], "error": type(error).__name__ + ":" + str(error)[:100]})
            fixture.reset_tasks()
        return {
            "suite": "voice", "rows": len(rows), "passed_rows": passed,
            "accuracy": round(passed / len(rows), 6), "parity": round(parity / len(rows), 6),
            "tp": passed, "fp": len(rows) - passed, "fn": 0, "tn": 0,
            "threshold": 0.95, "passed": passed / len(rows) >= 0.95,
            "failed": failures,
        }
    finally:
        fixture.close()


def evaluate_antispam():
    rows = load("antispam.jsonl")
    fixture = RuntimeFixture()
    passed = 0
    duplicates = 0
    leaks = 0
    failures = []
    try:
        for row in rows:
            chat = fixture.new_chat()
            kind = row["kind"]
            try:
                fixture.clear_queue()
                errors = []
                if kind == "replay_same_mid":
                    for _ in range(row["replays"]):
                        fixture.send(chat, row["text"], "peer", mid=1)
                    tasks = fixture.tasks(chat)
                    if len(tasks) != 1:
                        errors.append(f"count {len(tasks)}")
                        duplicates += max(0, len(tasks) - 1)
                    if len(fixture.store.db.execute("SELECT 1 FROM jm_tasks WHERE scope=?", (fixture.store.archive.scope(11, chat),)).fetchall()) != 1:
                        duplicates += 1
                elif kind == "restart_replay":
                    fixture.send(chat, row["text"], "peer", mid=1)
                    path, key = fixture.path, fixture.key
                    fixture.account.close()
                    fixture.account = fixture.bot.open_profile(path, key)
                    fixture.store = fixture.account.store
                    fixture.send(chat, row["text"], "peer", mid=1)
                    tasks = fixture.tasks(chat)
                    if len(tasks) != 1:
                        errors.append(f"count {len(tasks)}")
                        duplicates += max(0, len(tasks) - 1)
                elif kind == "multi_action_replay":
                    fixture.send(chat, row["text"], "peer", mid=1)
                    first = [t["id"] for t in fixture.tasks(chat)]
                    fixture.send(chat, row["text"], "peer", mid=1)
                    second = [t["id"] for t in fixture.tasks(chat)]
                    if len(first) != 3 or first != second:
                        errors.append("multi ids/count")
                        duplicates += abs(len(second) - len(first))
                elif kind == "silent_candidate":
                    fixture.clear_queue()
                    fixture.send(chat, row["text"], "peer", mid=1)
                    tasks = fixture.tasks(chat)
                    jobs = fixture.store.db.execute("SELECT count(*) FROM queue").fetchone()[0]
                    if len(tasks) != 1 or tasks[0]["status"] != "NEEDS_CONFIRMATION":
                        errors.append("candidate state")
                    if jobs != 0:
                        errors.append(f"notifications {jobs}")
                        leaks += jobs
                elif kind == "overdue_once":
                    fixture.send(chat, row["text"], "peer", mid=1)
                    fixture.clear_queue()
                    with fixture.store.db:
                        fixture.store.memory.step(fixture.now + 61)
                        fixture.store.memory.step(fixture.now + 61)
                        fixture.store.memory.step(fixture.now + 120)
                    tasks = fixture.tasks(chat)
                    jobs = fixture.store.db.execute("SELECT count(*) FROM queue").fetchone()[0]
                    if len(tasks) != 1 or tasks[0]["status"] != "PENDING":
                        errors.append("overdue state")
                    if jobs != 1:
                        errors.append(f"overdue notifications {jobs}")
                        duplicates += max(0, jobs - 1)
                elif kind == "protected_ignored":
                    fixture.send(chat, row["text"], "peer", mid=1, has_protected_content=True)
                    if fixture.tasks(chat):
                        errors.append("protected created task")
                        leaks += 1
                elif kind == "uncertain_ignored":
                    fixture.send(chat, row["text"], "peer", mid=1)
                    jobs = fixture.store.db.execute("SELECT count(*) FROM queue").fetchone()[0]
                    if fixture.tasks(chat) or jobs:
                        errors.append("uncertain leak")
                        leaks += 1
                elif kind == "group_key":
                    fixture.send(chat, row["text"], "peer", mid=1)
                    tasks = fixture.tasks(chat)
                    if len(tasks) != 2:
                        errors.append("group count")
                    elif len({t.get("group_key") for t in tasks}) != 1 or len({t.get("mid") for t in tasks}) != 1:
                        errors.append("group key missing")
                    fixture.send(chat, row["text"], "peer", mid=1)
                    if len(fixture.tasks(chat)) != 2:
                        errors.append("group replay duplicate")
                        duplicates += len(fixture.tasks(chat)) - 2
                elif kind == "duplicate_text_different_mid":
                    fixture.send(chat, row["text"], "peer", mid=1)
                    fixture.send(chat, row["text"], "peer", mid=2)
                    tasks = fixture.tasks(chat)
                    if len(tasks) != 1:
                        errors.append(f"duplicate count {len(tasks)}")
                        duplicates += max(0, len(tasks) - 1)
                elif kind == "voice_replay":
                    fixture.send_voice_text(chat, row["text"], "peer", mid=1)
                    # Re-deliver the same source through the text/archive path;
                    # memory_seen tombstones must keep it idempotent.
                    fixture.send(chat, row["text"], "peer", mid=1)
                    tasks = fixture.tasks(chat)
                    if len(tasks) != 1:
                        errors.append(f"voice replay count {len(tasks)}")
                        duplicates += max(0, len(tasks) - 1)
            except Exception as error:
                errors = [type(error).__name__ + ":" + str(error)[:100]]
            fixture.reset_tasks()
            if errors:
                if len(failures) < 20:
                    failures.append({"id": row["id"], "kind": kind, "errors": errors})
            else:
                passed += 1
        return {
            "suite": "anti_spam", "rows": len(rows), "passed_rows": passed,
            "accuracy": round(passed / len(rows), 6),
            "duplicate_count": duplicates, "leak_count": leaks,
            "restored_count": 0, "tp": passed, "fp": len(rows) - passed,
            "fn": 0, "tn": 0, "threshold": 1.0,
            "passed": passed == len(rows) and duplicates == 0 and leaks == 0,
            "failed": failures,
        }
    finally:
        fixture.close()


def evaluate_cleanup():
    rows = load("cleanup.jsonl")
    fixture = RuntimeFixture()
    from reminders_engine import decide
    import secrets
    passed = 0
    restored = 0
    failures = []
    try:
        for index, row in enumerate(rows):
            chat = fixture.new_chat()
            try:
                stamp = fixture.now - 2 * 86400
                faulty_id = f"{index+1:012x}"
                valid_id = f"{index+100001:012x}"
                def plant(ident, text, mid, role):
                    item = {
                        "id": ident, "owner": 11, "chat": chat, "cid": "abc",
                        "mid": mid, "source_mid": mid, "part": 0,
                        "action_key": f"legacy:{ident}",
                        "temporal_binding": "local",
                        "source_type": "text", "source_message_time": stamp,
                        "source_author_id": 11 if role == "owner" else chat,
                        "source_sender": 11 if role == "owner" else chat,
                        "related_mid": None, "related_ids": [mid],
                        "body": text, "due": None, "deadline": fixture.now + 30 * 86400,
                        "status": "PENDING", "intent": "instruction", "assignee": "owner",
                        "source_name": "Синтетический диалог", "timezone": ZONE,
                        "created_at": stamp, "updated_at": stamp,
                        "confidence": 0.9, "revision": 1,
                        "temporal": {"due": None, "end": None, "precision": "none",
                                     "expression": "", "label": "не указан"},
                        "temporal_expression": "", "notified_due": None,
                    }
                    fixture.store.memory.write(item)
                    return item
                with fixture.store.db:
                    faulty = plant(faulty_id, row["faulty_text"], 1, row["faulty_role"])
                    valid = plant(valid_id, row["valid_text"], 2, "peer")
                    fixture.store.memory.notify_task(faulty, "Задача сохранена")
                candidates = fixture.store.memory.cleanup_candidates(11, fixture.now)
                ids = [c["id"] for c in candidates]
                errors = []
                if faulty_id not in ids:
                    errors.append("faulty not detected")
                if valid_id in ids:
                    errors.append("valid flagged")
                fixture.store.db.execute(
                    "SELECT count(*) FROM jm_delivery WHERE identity=?",
                    (fixture.store.index(("memory_task", 11, faulty_id)),),
                )
                fixture.store.memory.apply_cleanup(11, faulty_id, accept=True, now=fixture.now)
                rows_now = fixture.tasks(chat)
                if any(t["id"] == faulty_id for t in rows_now):
                    errors.append("faulty still present")
                if not any(t["id"] == valid_id for t in rows_now):
                    errors.append("valid removed")
                if fixture.store.db.execute(
                    "SELECT count(*) FROM jm_delivery WHERE identity=?",
                    (fixture.store.index(("memory_task", 11, faulty_id)),),
                ).fetchone()[0] != 0:
                    errors.append("delivery not cancelled")
                diag = fixture.store.memory.diagnostics(11)
                if diag.get("deleted_false_positive", 0) < 1:
                    errors.append("diagnostics not updated")
                # Replay the original faulty source: must not resurrect.
                fixture.send(chat, row["faulty_text"], row["faulty_role"], mid=1, stamp=stamp)
                if any(t["body"] == row["faulty_text"] and t["id"] != valid_id for t in fixture.tasks(chat)):
                    errors.append("faulty restored")
                    restored += 1
            except Exception as error:
                errors = [type(error).__name__ + ":" + str(error)[:100]]
            fixture.reset_tasks()
            if errors:
                if len(failures) < 20:
                    failures.append({"id": row["id"], "errors": errors})
            else:
                passed += 1
        return {
            "suite": "cleanup", "rows": len(rows), "passed_rows": passed,
            "accuracy": round(passed / len(rows), 6), "restored_count": restored,
            "tp": passed, "fp": len(rows) - passed, "fn": 0, "tn": 0,
            "threshold": 1.0, "passed": passed == len(rows) and restored == 0,
            "failed": failures,
        }
    finally:
        fixture.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    parser.add_argument("--suites", default="all")
    parser.add_argument("--failures", type=Path)
    args = parser.parse_args()
    if os.name == "nt":
        from qa.local_qa_2511 import windows_import_compat
        windows_import_compat()
    sys.path.insert(0, str(ROOT))
    selected = None if args.suites == "all" else set(args.suites.split(","))
    suites = {}
    started = time.monotonic()
    runners = [
        ("labeled", evaluate_labeled),
        ("contrast", evaluate_contrast),
        ("executor", evaluate_executor),
        ("temporal", evaluate_temporal),
        ("multitask", evaluate_multitask),
        ("scenarios", evaluate_scenarios),
        ("clarifications", evaluate_clarifications),
        ("voice", evaluate_voice),
        ("antispam", evaluate_antispam),
        ("cleanup", evaluate_cleanup),
    ]
    for name, runner in runners:
        if selected is not None and name not in selected:
            continue
        suites[name] = runner()
        print(json.dumps({k: v for k, v in suites[name].items()
                          if k not in ("categories", "failed", "failed_ids")},
                         ensure_ascii=False), flush=True)
    manifest = json.loads((CORPUS / "manifest.json").read_text(encoding="utf-8"))
    failed = [name for name, value in suites.items() if not value.get("passed", False)]
    report = {
        "format": 1,
        "release": "2.5.6 RC",
        "synthetic_only": True,
        "corpus_manifest_sha256": sha256(CORPUS / "manifest.json"),
        "corpus": manifest,
        "seconds": round(time.monotonic() - started, 3),
        "suites": suites,
        "failed_suites": failed,
        "passed": not failed,
    }
    if args.failures:
        args.failures.write_text(
            json.dumps({k: v.get("failed", v.get("failed_ids", [])) for k, v in suites.items()},
                       ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                               encoding="utf-8")
    print(json.dumps({"failed_suites": failed, "seconds": report["seconds"]}, ensure_ascii=False))
    raise SystemExit(bool(failed))


if __name__ == "__main__":
    main()
