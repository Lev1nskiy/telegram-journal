"""Evaluate Reminders 2.5.6 against the independent natural Russian corpus.

The evaluator exercises the real engine, context/refinement pipeline, durable
voice completion path, anti-spam and cleanup handlers.  It can also be imported
by the LLM comparison script to pass an advisor into ``decide()``.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
import argparse
import hashlib
import json
import os
import re
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
CORPUS = Path(os.environ.get("JOURNAL_INDEPENDENT_CORPUS", ROOT / "qa" / "corpus256_independent"))
SPLITS = ("development", "calibration", "validation", "held-out")
ZONE = "Europe/Moscow"
TZ = ZoneInfo(ZONE)
META = json.loads((CORPUS / "manifest.json").read_text(encoding="utf-8"))
BASE_STAMP = int(META["base_stamp"])

CASUAL_CATEGORIES = {
    "casual_negative", "greeting_social_sarcasm", "question_info",
    "immediate_local", "past_report", "wish_hypothetical_quote",
}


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
        "f1": round(f1, 6),
        "false_positive_rate": round(fp / max(1, fp + tn), 6),
        "sample": tp + fp + fn + tn,
    }


def norm_action(value):
    from journal_nlp import normalize
    text = normalize(value or "")
    text = re.sub(r"[^а-яa-z0-9 ]+", " ", text)
    text = re.sub(r"^(?:слушай|слышь|ну|короче|блин|бля|пожалуйста|плиз|пж|ок|ладно|так|просто)\s+", "", text.strip())
    return " ".join(text.split())


def evaluate_labeled(advisor=None):
    from reminders_engine import decide
    rows = load("labeled.jsonl")
    results = []
    for row in rows:
        decision = decide(row["text"], row["role"], BASE_STAMP, ZONE,
                          source_type="text", advisor=advisor)
        pred_label = {"CREATE_TASK": "task", "DEFER_DECISION": "defer", "IGNORE": "ignore"}.get(
            decision.decision, "other")
        results.append({
            "row": row, "decision": decision, "pred_task": decision.decision == "CREATE_TASK",
            "pred_label": pred_label,
        })

    def metrics(selected):
        tp = sum(r["row"]["expected_task"] and r["pred_task"] for r in selected)
        fp = sum((not r["row"]["expected_task"]) and r["pred_task"] for r in selected)
        fn = sum(r["row"]["expected_task"] and not r["pred_task"] for r in selected)
        tn = len(selected) - tp - fp - fn
        value = binary_metrics(tp, fp, fn, tn)
        deferred = [r for r in selected if r["row"]["category"] == "deferred_task"]
        value["deferred_sample"] = len(deferred)
        value["deferred_recall"] = round(
            sum(r["pred_task"] for r in deferred) / max(1, len(deferred)), 6)
        casual = [r for r in selected if r["row"]["category"] in CASUAL_CATEGORIES]
        casual_fp = sum(r["pred_task"] for r in casual)
        casual_defer = sum(r["pred_label"] == "defer" for r in casual)
        value["casual_sample"] = len(casual)
        value["casual_fp_count"] = casual_fp
        value["casual_fp_rate"] = round(casual_fp / max(1, len(casual)), 6)
        value["casual_defer_count"] = casual_defer
        value["decision_accuracy"] = round(
            sum(r["pred_label"] == r["row"]["expected_label"] for r in selected) / max(1, len(selected)), 6)
        return value

    per_split = {split: metrics([r for r in results if r["row"]["split"] == split]) for split in SPLITS}
    full = metrics(results)
    held = per_split["held-out"]
    categories = {}
    for category in sorted({r["row"]["category"] for r in results}):
        selected = [r for r in results if r["row"]["category"] == category]
        tp = sum(r["row"]["expected_task"] and r["pred_task"] for r in selected)
        fp = sum((not r["row"]["expected_task"]) and r["pred_task"] for r in selected)
        fn = sum(r["row"]["expected_task"] and not r["pred_task"] for r in selected)
        tn = len(selected) - tp - fp - fn
        bucket = binary_metrics(tp, fp, fn, tn)
        bucket["defer_predictions"] = sum(r["pred_label"] == "defer" for r in selected)
        categories[category] = bucket
    # Executor metric over explicitly labelled actor rows.
    exec_rows = [r for r in results if r["row"].get("expected_executor")]
    exec_correct = sum(r["decision"].executor == r["row"]["expected_executor"] for r in exec_rows)
    per_executor = {}
    for bucket_name in sorted({r["row"]["expected_executor"] for r in exec_rows}):
        selected = [r for r in exec_rows if r["row"]["expected_executor"] == bucket_name]
        correct = sum(r["decision"].executor == r["row"]["expected_executor"] for r in selected)
        per_executor[bucket_name] = {"n": len(selected), "correct": correct,
                                     "accuracy": round(correct / len(selected), 6)}
    executor = {
        "rows": len(exec_rows), "correct": exec_correct,
        "accuracy": round(exec_correct / max(1, len(exec_rows)), 6),
        "per_class": per_executor,
        "threshold": 0.97,
    }
    # Temporal metric for rows carrying an explicit expected deadline.
    from journal_nlp import temporal
    temp_rows = [r for r in results if r["row"].get("expected_temporal")]
    temp_failures = []
    temp_correct = 0
    for r in temp_rows:
        row = r["row"]
        expected = row["expected_temporal"]
        actual = temporal(row["text"], BASE_STAMP, ZONE)
        ok = (actual.precision == expected["precision"] and actual.due == expected["due"]
              and actual.end == expected["end"])
        temp_correct += ok
        if not ok and len(temp_failures) < 60:
            temp_failures.append({
                "id": row["id"], "split": row["split"], "category": row["category"],
                "text": row["text"], "expected": expected,
                "actual": {"precision": actual.precision, "due": actual.due,
                           "end": actual.end, "label": actual.label},
            })
    temporal_named = {
        "rows": len(temp_rows), "correct": temp_correct,
        "accuracy": round(temp_correct / max(1, len(temp_rows)), 6),
        "threshold": 0.97, "failures": temp_failures,
    }
    failures = []
    for r in results:
        row = r["row"]
        if r["pred_label"] != row["expected_label"] and len(failures) < 120:
            failures.append({
                "id": row["id"], "split": row["split"], "category": row["category"],
                "role": row["role"], "text": row["text"],
                "expected": row["expected_label"], "actual": r["pred_label"],
                "executor": r["decision"].executor, "reason": r["decision"].reason_code,
            })
    passed = (held["precision"] >= 0.98 and held["deferred_recall"] >= 0.90
              and held["casual_fp_rate"] <= 0.01
              and full["precision"] >= 0.98 and full["deferred_recall"] >= 0.90
              and full["casual_fp_rate"] <= 0.01
              and executor["accuracy"] >= 0.97 and temporal_named["accuracy"] >= 0.97)
    return {
        "suite": "independent_labeled",
        "rows": len(rows),
        "full": full,
        "held_out": held,
        "per_split": per_split,
        "categories": categories,
        "executor": executor,
        "temporal": temporal_named,
        "thresholds": {
            "precision_gte": 0.98, "deferred_recall_gte": 0.90,
            "casual_fp_rate_lte": 0.01, "executor_gte": 0.97, "temporal_gte": 0.97,
        },
        "passed": passed,
        "failed": failures,
    }


def evaluate_temporal():
    from journal_nlp import temporal
    rows = load("temporal.jsonl")
    failures = []
    correct = 0
    for row in rows:
        actual = temporal(row["text"], row["stamp"], row["zone"])
        ok = (actual.precision == row["expected_precision"]
              and actual.due == row["expected_due"]
              and actual.end == row["expected_end"])
        correct += ok
        if not ok and len(failures) < 60:
            failures.append({
                "id": row["id"], "split": row["split"], "text": row["text"],
                "expected": {k: row[k] for k in ("expected_precision", "expected_due", "expected_end")},
                "actual": {"precision": actual.precision, "due": actual.due,
                           "end": actual.end, "label": actual.label},
            })
    accuracy = correct / len(rows)
    return {
        "suite": "independent_temporal", "rows": len(rows), "correct": correct,
        "accuracy": round(accuracy, 6), "threshold": 0.97,
        "passed": accuracy >= 0.97, "failed": failures,
    }


def evaluate_multitask(advisor=None):
    from reminders_engine import decide_many
    rows = load("multitask.jsonl")
    tp = fp = fn = 0
    exact = 0
    failures = []
    for row in rows:
        decisions = decide_many(row["text"], row["role"], BASE_STAMP, ZONE, advisor=advisor)
        actual = [norm_action(d.action) for d in decisions
                  if d.decision in ("CREATE_TASK", "DEFER_DECISION")]
        expected = [norm_action(v) for v in row["expected_actions"]]
        exp_set, act_set = set(expected), set(actual)
        local_tp = len(exp_set & act_set)
        local_fp = len(act_set - exp_set)
        local_fn = len(exp_set - act_set)
        tp += local_tp; fp += local_fp; fn += local_fn
        if actual == expected:
            exact += 1
        elif len(failures) < 60:
            failures.append({
                "id": row["id"], "split": row["split"], "role": row["role"],
                "text": row["text"], "expected": expected, "actual": actual,
            })
    precision = tp / max(1, tp + fp)
    recall = tp / max(1, tp + fn)
    f1 = 2 * precision * recall / max(1e-15, precision + recall)
    return {
        "suite": "independent_multitask", "rows": len(rows),
        "tp": tp, "fp": fp, "fn": fn,
        "precision": round(precision, 6), "recall": round(recall, 6),
        "f1": round(f1, 6), "exact_rows": exact,
        "threshold": 0.95, "passed": f1 >= 0.95, "failed": failures,
    }


def run_dialog_suite(name, rows):
    from qa.benchmark_reminders_256 import RuntimeFixture, check_expected
    fixture = RuntimeFixture(now=BASE_STAMP)
    passed = 0
    tp = fp = fn = 0
    failures = []
    try:
        for row in rows:
            chat = fixture.new_chat()
            last_stamp = fixture.now
            try:
                for pos, message in enumerate(row["messages"]):
                    stamp = fixture.now + pos
                    last_stamp = stamp
                    sender = message.get("sender", "peer")
                    if sender == "voice":
                        fixture.send_voice_text(chat, message["text"], "peer", mid=pos + 1, stamp=stamp)
                    else:
                        fixture.send(chat, message["text"], sender, mid=pos + 1, stamp=stamp)
                tasks = fixture.tasks(chat)
                errors = check_expected(tasks, row.get("expected", {}), last_stamp)
                expected_count = row.get("expected", {}).get("count", len(tasks))
            except Exception as error:
                tasks = []
                expected_count = row.get("expected", {}).get("count", 1)
                errors = [type(error).__name__ + ": " + str(error)[:160]]
            fixture.reset_tasks()
            if errors:
                if len(failures) < 60:
                    failures.append({"id": row["id"], "split": row["split"],
                                     "messages": row["messages"],
                                     "expected": row.get("expected"), "errors": errors})
                fn += max(1, expected_count)
                fp += max(0, len(tasks) - expected_count) if tasks else 0
            else:
                passed += 1
                tp += max(1, expected_count)
                fp += max(0, len(tasks) - expected_count)
        total = len(rows)
        accuracy = passed / max(1, total)
        precision = tp / max(1, tp + fp) if tp or fp else 1.0
        recall = tp / max(1, tp + fn) if tp or fn else 1.0
        f1 = 2 * precision * recall / max(1e-15, precision + recall)
        return {
            "suite": name, "rows": total, "passed_rows": passed,
            "failed_rows": total - passed,
            "accuracy": round(accuracy, 6),
            "precision": round(precision, 6), "recall": round(recall, 6),
            "f1": round(f1, 6),
            "threshold": 0.95, "passed": accuracy >= 0.95 and f1 >= 0.95,
            "tp": tp, "fp": fp, "fn": fn, "tn": 0,
            "failed": failures,
        }
    finally:
        fixture.close()


def evaluate_clarifications():
    report = run_dialog_suite("independent_clarifications", load("clarifications.jsonl"))
    report["threshold"] = 0.95
    report["passed"] = report["accuracy"] >= 0.95 and report["f1"] >= 0.95
    return report


def evaluate_scenarios():
    report = run_dialog_suite("independent_scenarios", load("scenarios.jsonl"))
    report["threshold"] = 0.95
    return report


def evaluate_voice():
    from qa.benchmark_reminders_256 import RuntimeFixture
    from reminders_engine import decide
    rows = load("voice.jsonl")
    fixture = RuntimeFixture(now=BASE_STAMP)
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
                voice_decision = decide(row["text"], row["role"], BASE_STAMP, ZONE, source_type="voice")
                text_decision = decide(row["text"], row["role"], BASE_STAMP, ZONE, source_type="text")
                same = voice_decision.decision == text_decision.decision
                parity += same
                source_ok = (not tasks) or tasks[0].get("source_type") == "voice"
                executor_ok = (not row.get("expected_executor")) or (
                    bool(tasks) and tasks[0].get("executor") == row["expected_executor"])
                if actual == expected and same and source_ok and executor_ok:
                    passed += 1
                elif len(failures) < 60:
                    failures.append({
                        "id": row["id"], "split": row["split"], "role": row["role"],
                        "text": row["text"], "expected": expected, "actual": actual,
                        "parity": same, "decision": voice_decision.decision,
                        "tasks": [{"status": t.get("status"), "executor": t.get("executor"),
                                   "body": t.get("body")} for t in tasks],
                    })
            except Exception as error:
                if len(failures) < 60:
                    failures.append({"id": row["id"], "split": row["split"],
                                     "error": type(error).__name__ + ": " + str(error)[:160]})
            fixture.reset_tasks()
        accuracy = passed / len(rows)
        return {
            "suite": "independent_voice", "rows": len(rows), "passed_rows": passed,
            "accuracy": round(accuracy, 6), "parity": round(parity / len(rows), 6),
            "threshold": 0.95, "passed": accuracy >= 0.95 and parity >= 0.95,
            "tp": passed, "fp": len(rows) - passed, "fn": 0, "tn": 0, "failed": failures,
        }
    finally:
        fixture.close()


def evaluate_antispam():
    from qa.benchmark_reminders_256 import RuntimeFixture
    rows = load("antispam.jsonl")
    fixture = RuntimeFixture(now=BASE_STAMP)
    passed = 0
    duplicates = leaks = 0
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
                        errors.append(f"multi ids/count {len(first)}/{len(second)}")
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
                    elif len({t.get("group_key") for t in tasks}) != 1:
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
                    fixture.send(chat, row["text"], "peer", mid=1)
                    tasks = fixture.tasks(chat)
                    if len(tasks) != 1:
                        errors.append(f"voice replay count {len(tasks)}")
                        duplicates += max(0, len(tasks) - 1)
                if errors and len(failures) < 40:
                    failures.append({"id": row["id"], "split": row["split"], "kind": kind,
                                     "errors": errors, "text": row["text"]})
            except Exception as error:
                if len(failures) < 40:
                    failures.append({"id": row["id"], "split": row["split"], "kind": kind,
                                     "errors": [type(error).__name__ + ": " + str(error)[:120]]})
            fixture.reset_tasks()
            if not errors:
                passed += 1
        return {
            "suite": "independent_antispam", "rows": len(rows), "passed_rows": passed,
            "accuracy": round(passed / len(rows), 6),
            "duplicate_count": duplicates, "leak_count": leaks, "restored_count": 0,
            "threshold": 1.0,
            "passed": passed == len(rows) and duplicates == 0 and leaks == 0,
            "failed": failures,
        }
    finally:
        fixture.close()


def evaluate_cleanup():
    from qa.benchmark_reminders_256 import RuntimeFixture
    rows = load("cleanup.jsonl")
    fixture = RuntimeFixture(now=BASE_STAMP)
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
                        "action_key": f"legacy:{ident}", "temporal_binding": "local",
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
                fixture.store.memory.apply_cleanup(11, faulty_id, accept=True, now=fixture.now)
                rows_now = fixture.tasks(chat)
                if any(t["id"] == faulty_id for t in rows_now):
                    errors.append("faulty still present")
                if not any(t["id"] == valid_id for t in rows_now):
                    errors.append("valid removed")
                diag = fixture.store.memory.diagnostics(11)
                if diag.get("deleted_false_positive", 0) < 1:
                    errors.append("diagnostics not updated")
                fixture.send(chat, row["faulty_text"], row["faulty_role"], mid=1, stamp=stamp)
                if any(t["body"] == row["faulty_text"] and t["id"] != valid_id for t in fixture.tasks(chat)):
                    errors.append("faulty restored")
                    restored += 1
                if errors and len(failures) < 40:
                    failures.append({"id": row["id"], "split": row["split"], "errors": errors,
                                     "faulty_text": row["faulty_text"]})
            except Exception as error:
                errors = [type(error).__name__ + ": " + str(error)[:120]]
                if len(failures) < 40:
                    failures.append({"id": row["id"], "split": row["split"], "errors": errors})
            fixture.reset_tasks()
            if not errors:
                passed += 1
        return {
            "suite": "independent_cleanup", "rows": len(rows), "passed_rows": passed,
            "accuracy": round(passed / len(rows), 6), "restored_count": restored,
            "threshold": 1.0,
            "passed": passed == len(rows) and restored == 0,
            "failed": failures,
        }
    finally:
        fixture.close()


def evaluate_cross_profile_leakage():
    """Two encrypted profiles with distinct owners; no tasks/callbacks cross over."""
    from cryptography.fernet import Fernet
    import tempfile
    from qa.benchmark_reminders_256 import RuntimeFixture
    import bot_22_experimental as bot
    leak = 0
    checks = {}

    class Profile:
        def __init__(self, owner, chat):
            self.owner = owner
            self.chat = chat
            self.tmp = tempfile.TemporaryDirectory()
            self.path = Path(self.tmp.name) / "profile.sqlite3"
            self.key = Fernet.generate_key()
            self.account = bot.open_profile(self.path, self.key)
            self.store = self.account.store
            with self.store.db:
                self.store.put(owner, "owner")
                self.store.put(True, "conn", "abc")
                self.store.put({"mode": "active", "cid": "abc", "since": 0, "days": 30},
                               "ja_policy", owner, chat)
                self.store.put(0, "memory_enabled", owner, chat)

        def send(self, text, role="peer", mid=1, stamp=BASE_STAMP):
            sender = self.owner if role == "owner" else self.chat
            payload = {
                "message_id": mid, "business_connection_id": "abc", "date": stamp,
                "text": text, "from": {"id": sender},
                "chat": {"id": self.chat, "type": "private", "first_name": "Тест"},
            }
            with self.store.db:
                bot.handle(self.store, {"business_message": payload}, None, None, received_at=stamp)

        def tasks(self):
            return [self.store.unpack(r[0]) for r in self.store.db.execute("SELECT data FROM jm_tasks")]

        def close(self):
            self.account.close()
            self.tmp.cleanup()

    a = Profile(101, 901)
    b = Profile(202, 902)
    try:
        a.send("Скинь отчёт по проекту завтра", mid=1)
        b.send("Проверь сервер через час", mid=1)
        a_tasks = a.tasks()
        b_tasks = b.tasks()
        checks["tasks_created"] = len(a_tasks) == 1 and len(b_tasks) == 1
        if not checks["tasks_created"]:
            leak += 1
        # Owner-scoped read and wrong-owner mutation attempts.
        if a.store.memory.rows(202) or b.store.memory.rows(101):
            leak += 1
            checks["cross_rows_visible"] = True
        else:
            checks["cross_rows_visible"] = False
        if b.store.memory.rows(202, 901):
            leak += 1
            checks["cross_chat_rows_visible"] = True
        else:
            checks["cross_chat_rows_visible"] = False
        if a.store.memory.get_task(202, a_tasks[0]["id"]) or b.store.memory.get_task(101, b_tasks[0]["id"]):
            leak += 1
            checks["cross_get_task"] = True
        else:
            checks["cross_get_task"] = False
        # Wrong-owner clear/reject/cleanup attempts must be no-ops and must not delete the other profile.
        b.store.memory.clear_all_tasks(101, BASE_STAMP + 10)
        b.store.memory.reject_task(101, b_tasks[0])
        b.store.memory.apply_cleanup(101, b_tasks[0]["id"], accept=True)
        if len(b.tasks()) != 1 or not b.tasks()[0].get("status"):
            leak += 1
            checks["wrong_owner_mutated"] = True
        else:
            checks["wrong_owner_mutated"] = False
        # Clearing profile A must not affect profile B.
        a.store.memory.clear_all_tasks(101, BASE_STAMP + 20)
        if a.tasks() or len(b.tasks()) != 1:
            leak += 1
            checks["clear_cross_profile"] = True
        else:
            checks["clear_cross_profile"] = False
        # Callback from foreign owner must be ignored.
        with b.store.db:
            bot.handle(b.store, {"callback_query": {
                "id": "x", "from": {"id": 101},
                "message": {"chat": {"id": 101, "type": "private"}, "message_id": 1},
                "data": f"jm:false_positive:{b_tasks[0]['id']}:{b_tasks[0]['revision']}",
            }}, None, None)
        if not b.tasks():
            leak += 1
            checks["foreign_callback_deleted"] = True
        else:
            checks["foreign_callback_deleted"] = False
        return {
            "suite": "independent_cross_profile_leakage",
            "checks": checks,
            "leak_count": leak,
            "threshold": 0,
            "passed": leak == 0,
        }
    finally:
        a.close()
        b.close()


def evaluate_all(advisor=None, *, include_dialogues=True):
    started = time.monotonic()
    if os.name == "nt":
        from qa.local_qa_2511 import windows_import_compat
        windows_import_compat()
    suites = {}
    suites["labeled"] = evaluate_labeled(advisor)
    suites["temporal"] = evaluate_temporal()
    suites["multitask"] = evaluate_multitask(advisor)
    if include_dialogues:
        suites["clarifications"] = evaluate_clarifications()
        suites["scenarios"] = evaluate_scenarios()
        suites["voice"] = evaluate_voice()
        suites["antispam"] = evaluate_antispam()
        suites["cleanup"] = evaluate_cleanup()
        suites["leakage"] = evaluate_cross_profile_leakage()
    failed = [name for name, value in suites.items() if not value.get("passed", False)]
    thresholds_ok = (
        suites["labeled"]["full"]["precision"] >= 0.98
        and suites["labeled"]["full"]["deferred_recall"] >= 0.90
        and suites["labeled"]["full"]["casual_fp_rate"] <= 0.01
        and suites["labeled"]["executor"]["accuracy"] >= 0.97
        and suites["labeled"]["temporal"]["accuracy"] >= 0.97
        and suites["multitask"]["f1"] >= 0.95
        and (not include_dialogues or (
            suites["clarifications"]["f1"] >= 0.95
            and suites["antispam"]["duplicate_count"] == 0
            and suites["antispam"]["leak_count"] == 0
            and suites["cleanup"]["restored_count"] == 0
            and suites["leakage"]["leak_count"] == 0
        ))
    )
    report = {
        "format": 1,
        "release": "2.5.6 RC",
        "suite": "independent_natural_russian_256",
        "synthetic_only": True,
        "corpus_manifest_sha256": sha256(CORPUS / "manifest.json"),
        "corpus": META,
        "seconds": round(time.monotonic() - started, 3),
        "suites": suites,
        "failed_suites": failed,
        "thresholds_ok": thresholds_ok,
        "passed": thresholds_ok and not failed,
    }
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if os.name == "nt":
        from qa.local_qa_2511 import windows_import_compat
        windows_import_compat()
    os.environ["JOURNAL_REMINDERS_LLM_MODE"] = "disabled"
    from reminders_engine import reset_advisor_cache
    reset_advisor_cache()
    report = evaluate_all()
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    summary = {}
    for name, suite in report["suites"].items():
        summary[name] = {k: v for k, v in suite.items()
                         if k not in ("failed", "categories", "per_split", "corpus")}
    print(json.dumps({"passed": report["passed"], "failed_suites": report["failed_suites"],
                      "seconds": report["seconds"], "suites": summary}, ensure_ascii=False, indent=2))
    raise SystemExit(not report["passed"])


if __name__ == "__main__":
    main()
