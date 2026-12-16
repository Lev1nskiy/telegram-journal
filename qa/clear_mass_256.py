"""Mass task-clear QA for Reminders 2.5.6 RC.

Exercises the real encrypted profile/UI/callbacks for 0, 1, 10, 100 and 1000
active tasks, including queued reminders, cancellation, replay, edits, restart,
simulated code rollback, archive/settings/Story/briefing preservation and new
tasks after clear.  Synthetic data only; no production accounts.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from zoneinfo import ZoneInfo
import argparse
import json
import os
import sys
import threading
import time
import traceback

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if os.name == "nt":
    from qa.local_qa_2511 import windows_import_compat
    windows_import_compat()

from qa.benchmark_reminders_256 import RuntimeFixture
from qa.clear_scenarios_256 import (
    active_tasks, callback, command, find_button, jobs, plant_legacy,
    tasks_all,
)
import bot_22_experimental as bot

ZONE = "Europe/Moscow"


def ui_clear(fixture, *, confirm=True):
    fixture.clear_queue()
    command(fixture, "/tasks_clear", mid=900 + fixture.now % 100000)
    card = [p for m, p in jobs(fixture) if m in ("sendMessage", "editMessageText")][-1]
    label = "Очистить все задачи" if confirm else "Отмена"
    data = find_button(card, label)
    callback(fixture, data, "q-clear-mass")
    answers = [p for m, p in jobs(fixture) if m == "answerCallbackQuery"]
    return card, answers[-1] if answers else {}


def seed_preserved_state(fixture):
    with fixture.store.db:
        fixture.store.put(11, "owner")
        # archive rows are created by send; add explicit version row to preserve archive data
        fixture.store.put({"mode": "watch", "session": "synthetic-mass"}, "story_state", 11)
        fixture.store.put({"consent_status": "GRANTED", "version": 1}, "story_consent", 11)
        fixture.store.put({
            "enabled": True, "time": "07:00", "timezone": ZONE,
            "days": list(range(7)), "send_empty": True, "late_minutes": 180,
            "revision": 2,
        }, "briefing_settings", 11)
        fixture.store.put("Asia/Yekaterinburg", "memory_timezone", 11)
        fixture.store.put([100, 24], "memory_context", 11, 1)
        fixture.store.put("compact", "notification_display_mode", 11)
        fixture.store.put({"owner": 11, "nested": ["archive-keep"]}, "qa_preserved", 11)
        fixture.store.db.execute(
            "CREATE TABLE IF NOT EXISTS jr_priority(id INTEGER PRIMARY KEY, priority INTEGER, created REAL)"
        )
        fixture.store.db.execute(
            "CREATE TABLE IF NOT EXISTS jr_sends(id INTEGER PRIMARY KEY, state TEXT, run TEXT, updated REAL)"
        )


def snapshot_preserved(fixture):
    db = fixture.store.db
    return {
        "archive_messages": db.execute("SELECT count(*) FROM ja_messages").fetchone()[0],
        "archive_versions": db.execute("SELECT count(*) FROM ja_versions").fetchone()[0],
        "story_state": fixture.store.get("story_state", 11),
        "story_consent": fixture.store.get("story_consent", 11),
        "briefing_settings": fixture.store.get("briefing_settings", 11),
        "memory_timezone": fixture.store.get("memory_timezone", 11),
        "memory_context": fixture.store.get("memory_context", 11, 1),
        "notification_display_mode": fixture.store.get("notification_display_mode", 11),
        "qa_preserved": fixture.store.get("qa_preserved", 11),
    }


def plant_mass(fixture, count, *, base_mid=1000):
    chats = [1]
    for i in range(count):
        ident = f"{i + 1:012x}"
        mid = base_mid + i + 1
        mode = i % 4
        status = "SCHEDULED" if mode in (0, 1) else "PENDING" if mode == 2 else "NEEDS_CONFIRMATION"
        due = fixture.now + 3600 + i if status == "SCHEDULED" else None
        stamp = fixture.now - 2 * 86400 + (i % 3600)
        item = {
            "id": ident, "owner": 11, "chat": chats[0], "cid": "abc", "mid": mid,
            "source_mid": mid, "part": 0, "action_key": f"mass:{ident}",
            "temporal_binding": "local", "source_type": "text",
            "source_message_time": stamp,
            "source_author_id": chats[0], "source_sender": chats[0],
            "related_mid": None, "related_ids": [mid],
            "body": f"Синтетическая задача {i + 1}", "due": due,
            "deadline": fixture.now + 30 * 86400, "status": status,
            "intent": "instruction", "assignee": "owner",
            "source_name": "Синтетический диалог", "timezone": ZONE,
            "created_at": stamp, "updated_at": stamp,
            "confidence": 0.9, "revision": 1,
            "temporal": {"due": due, "end": None,
                         "precision": "exact" if due else "none",
                         "expression": "", "label": "не указан"},
            "temporal_expression": "", "notified_due": None,
        }
        with fixture.store.db:
            fixture.store.memory.write(item)
            if status == "SCHEDULED" and i % 4 == 0:
                fixture.store.memory.notify_task(item, "Задача сохранена")
    # a completed history row must remain
    older = f"fffffffffff{count % 16:x}"[:12]
    history = {
        "id": older, "owner": 11, "chat": 1, "cid": "abc", "mid": 1,
        "source_mid": 1, "part": 0, "action_key": "mass:history",
        "temporal_binding": "local", "source_type": "text",
        "source_message_time": fixture.now - 5 * 86400,
        "source_author_id": 1, "source_sender": 1,
        "related_mid": None, "related_ids": [1],
        "body": "Выполненная историческая задача", "due": None,
        "deadline": fixture.now + 30 * 86400, "status": "COMPLETED",
        "intent": "instruction", "assignee": "owner",
        "source_name": "Синтетический диалог", "timezone": ZONE,
        "created_at": fixture.now - 5 * 86400, "updated_at": fixture.now - 4 * 86400,
        "confidence": 0.9, "revision": 1,
        "temporal": {"due": None, "end": None, "precision": "none",
                     "expression": "", "label": "не указан"},
        "temporal_expression": "", "notified_due": None,
    }
    with fixture.store.db:
        fixture.store.memory.write(history)
    # seed archive and preserved settings after plant policy exists
    fixture.send(1, "Синтетическое архивное сообщение для сохранности", "peer", mid=77, stamp=fixture.now - 100)
    with fixture.store.db:
        fixture.store.memory.save(11, fixture.store.memory.pending(11))


def check_count(fixture, count):
    started = time.monotonic()
    plant_mass(fixture, count)
    seed_preserved_state(fixture)
    before = snapshot_preserved(fixture)
    active_before = len([t for t in fixture.store.memory.rows(11, include_other=True)
                         if t.get("status") in ("PENDING", "SCHEDULED", "NEEDS_CONFIRMATION")])
    queue_before = fixture.store.db.execute("SELECT count(*) FROM queue").fetchone()[0]
    delivery_before = fixture.store.db.execute("SELECT count(*) FROM jm_delivery").fetchone()[0]
    card, answer = ui_clear(fixture, confirm=True)
    elapsed = round(time.monotonic() - started, 3)
    active_after = [t for t in fixture.store.memory.rows(11, include_other=True)
                    if t.get("status") in ("PENDING", "SCHEDULED", "NEEDS_CONFIRMATION")]
    history_ok = any(t.get("body") == "Выполненная историческая задача" and t.get("status") == "COMPLETED"
                     for t in fixture.store.memory.rows(11, include_other=True))
    preserved = after = snapshot_preserved(fixture)
    # Callback response/card jobs are UI acknowledgements, not task reminders.
    # Delivery tables must be empty and a subsequent timer step must add nothing.
    task_delivery_left = fixture.store.db.execute("SELECT count(*) FROM jm_delivery").fetchone()[0]
    fixture.clear_queue()
    with fixture.store.db:
        fixture.store.memory.step(fixture.now + 5 * 86400)
    fired_after = fixture.store.db.execute("SELECT count(*) FROM queue").fetchone()[0]
    errors = []
    if active_before != count:
        errors.append(f"active_before {active_before} != {count}")
    if active_after:
        errors.append(f"active_after {len(active_after)}")
    if count > 0 and queue_before < 1:
        errors.append("expected queued reminders before clear")
    if count == 0 and queue_before != 0:
        errors.append("unexpected queued reminder for empty profile")
    if task_delivery_left != 0:
        errors.append("jm_delivery not empty after clear")
    if fired_after != 0:
        errors.append("reminder fired after clear")
    if not history_ok:
        errors.append("completed history lost")
    if preserved != before:
        errors.append("preserved state changed")
    if fixture.store.memory.clear_generation(11) != 1:
        errors.append("generation != 1")
    if fixture.store.memory.clear_watermark(11) <= 0:
        errors.append("watermark missing")
    if f"Очищено задач: {count}." not in answer.get("text", ""):
        errors.append("callback ack count mismatch: " + str(answer.get("text")))
    if count and f"Активных задач: {count}." not in card.get("text", ""):
        errors.append("confirmation card count mismatch")
    # replay all old sources and edit an old source: must not restore
    for i in range(min(count, 1000)):
        mid = 1000 + i + 1
        old_stamp = fixture.now - 2 * 86400 + (i % 3600)
        fixture.send(1, f"Синтетическая задача {i + 1}", "peer", mid=mid, stamp=old_stamp)
    if count:
        fixture.send(1, "Синтетическая задача 1", "peer", mid=1001, stamp=fixture.now - 2 * 86400)
    if active_tasks(fixture):
        errors.append(f"restored after replay {len(active_tasks(fixture))}")
    # new tasks after clear (boundary timestamp later than watermark)
    watermark = fixture.store.memory.clear_watermark(11)
    fixture.send(1, "Проверь сервер завтра", "peer", mid=500001, stamp=watermark + 1)
    rows_new = active_tasks(fixture)
    if len(rows_new) != 1 or "Проверь сервер" not in rows_new[0]["body"]:
        errors.append(f"new task after clear failed: {[(r['body'], r['status']) for r in rows_new]}")
    fixture.send(1, "Отправь отчёт завтра", "peer", mid=500002, stamp=watermark + 2)
    if len(active_tasks(fixture)) != 2:
        errors.append("second new task failed")
    return {
        "count": count, "active_before": active_before,
        "queue_before": queue_before, "delivery_before": delivery_before,
        "active_after": len(active_after), "seconds": elapsed,
        "errors": errors, "status": "PASS" if not errors else "FAIL",
    }


def check_cancel_and_p0():
    fixture = RuntimeFixture(now=int(time.time()))
    errors = []
    try:
        plant_mass(fixture, 10)
        # cancel via /tasks_clear
        fixture.clear_queue()
        command(fixture, "/tasks_clear", mid=77)
        card = [p for m, p in jobs(fixture) if m in ("sendMessage", "editMessageText")][-1]
        callback(fixture, find_button(card, "Отмена"), "q-cancel")
        if len(active_tasks(fixture)) != 10 or fixture.store.memory.clear_generation(11) != 0:
            errors.append("cancel via command mutated tasks/generation")
        # P0 button on /tasks -> ask -> cancel
        fixture.clear_queue()
        command(fixture, "/tasks", mid=78)
        card = [p for m, p in jobs(fixture) if m == "sendMessage"][-1]
        callback(fixture, find_button(card, "Очистить все задачи"), "q-ask")
        ask = [p for m, p in jobs(fixture) if m == "editMessageText"][-1]
        if "Очистить все задачи?" not in ask.get("text", ""):
            errors.append("P0 ask not shown")
        callback(fixture, find_button(ask, "Отмена"), "q-cancel2")
        if len(active_tasks(fixture)) != 10:
            errors.append("P0 cancel mutated tasks")
        callback(fixture, find_button([p for m, p in jobs(fixture) if m == "editMessageText"][-1], "Очистить все задачи"), "q-ask2")
        ask = [p for m, p in jobs(fixture) if m == "editMessageText"][-1]
        callback(fixture, find_button(ask, "Очистить все задачи"), "q-confirm")
        if active_tasks(fixture) or fixture.store.memory.clear_generation(11) != 1:
            errors.append("P0 confirm did not clear")
    finally:
        fixture.close()
    return {"scenario": "cancel_and_p0", "status": "PASS" if not errors else "FAIL", "errors": errors}


def check_restart_and_rollback():
    fixture = RuntimeFixture(now=int(time.time()))
    errors = []
    try:
        plant_mass(fixture, 100)
        seed_preserved_state(fixture)
        card, _ = ui_clear(fixture, confirm=True)
        watermark = fixture.store.memory.clear_watermark(11)
        path, key = fixture.path, fixture.key
        fixture.account.close()
        fixture.account = bot.open_profile(path, key)
        fixture.store = fixture.account.store
        if active_tasks(fixture):
            errors.append("tasks restored after restart")
        if fixture.store.memory.clear_generation(11) != 1 or fixture.store.memory.clear_watermark(11) != watermark:
            errors.append("generation/watermark lost after restart")
        # old replay after restart blocked
        fixture.send(1, "Синтетическая задача 1", "peer", mid=1001,
                     stamp=fixture.now - 2 * 86400)
        if active_tasks(fixture):
            errors.append("replay after restart restored task")
        # simulated 2.5.5.2 code rollback writer must not resurrect source
        from journal_memory import LegacyMemory
        policy = fixture.store.archive.policy(11, 1)
        message = {
            "message_id": 1001, "business_connection_id": "abc",
            "date": fixture.now - 2 * 86400, "text": "Синтетическая задача 1",
            "from": {"id": 1}, "chat": {"id": 1, "type": "private"},
        }
        LegacyMemory(fixture.store, fixture.store.archive, bot.format_time).observe(
            11, message, policy, fixture.now + 5)
        if active_tasks(fixture):
            errors.append("rollback writer restored old task")
        # new task survives restart
        fixture.send(1, "Проверь сервер завтра", "peer", mid=600001,
                     stamp=watermark + 10)
        rows = active_tasks(fixture)
        if len(rows) != 1 or "Проверь сервер" not in rows[0]["body"]:
            errors.append("new task after restart failed")
        # migration/open must not auto-clear pre-existing tasks (separate fixture)
    finally:
        fixture.close()
    fixture2 = RuntimeFixture(now=int(time.time()))
    try:
        plant_mass(fixture2, 50)
        path, key = fixture2.path, fixture2.key
        fixture2.account.close()
        fixture2.account = bot.open_profile(path, key)
        fixture2.store = fixture2.account.store
        if len(active_tasks(fixture2)) != 50:
            errors.append("open/migration auto-cleared tasks")
        if fixture2.store.memory.clear_generation(11) != 0:
            errors.append("unexpected generation before user clear")
    finally:
        fixture2.close()
    return {"scenario": "restart_rollback_no_auto_clear", "status": "PASS" if not errors else "FAIL", "errors": errors}


def check_boundary_and_archive():
    fixture = RuntimeFixture(now=int(time.time()))
    errors = []
    try:
        plant_mass(fixture, 100)
        seed_preserved_state(fixture)
        before = snapshot_preserved(fixture)
        card, _ = ui_clear(fixture, confirm=True)
        watermark = fixture.store.memory.clear_watermark(11)
        # old source at watermark? Tombstone old mid blocks even if same timestamp.
        fixture.send(1, "Синтетическая задача 1", "peer", mid=1001, stamp=watermark)
        if active_tasks(fixture):
            errors.append("tombstoned old source restored at watermark")
        # a brand-new message arriving at the same timestamp as clear is not an old source
        fixture.send(1, "Проверь сервер завтра", "peer", mid=700001, stamp=watermark)
        rows = active_tasks(fixture)
        if len(rows) != 1 or "Проверь сервер" not in rows[0]["body"]:
            errors.append(f"new simultaneous message not created: {[(r['body'], r['status']) for r in rows]}")
        after = snapshot_preserved(fixture)
        if before["archive_messages"] > after["archive_messages"]:
            errors.append("archive messages lost")
        if before["archive_versions"] > after["archive_versions"]:
            errors.append("archive versions lost")
        for key in ("story_state", "story_consent", "briefing_settings", "memory_timezone",
                    "memory_context", "notification_display_mode", "qa_preserved"):
            if before[key] != after[key]:
                errors.append("preserved key changed: " + key)
    finally:
        fixture.close()
    return {"scenario": "boundary_and_archive_preservation", "status": "PASS" if not errors else "FAIL", "errors": errors}


def check_concurrent_message():
    """Clear 1000 tasks while another profile connection posts a new message."""
    fixture = RuntimeFixture(now=int(time.time()))
    errors = []
    details = {}
    try:
        plant_mass(fixture, 1000)
        path, key = fixture.path, fixture.key
        barrier = threading.Barrier(2)
        clear_result = {}
        send_result = {}

        def clearer():
            account = bot.open_profile(path, key)
            try:
                store = account.store
                barrier.wait(timeout=15)
                with store.db:
                    clear_result.update(store.memory.clear_all_tasks(11, int(time.time())))
            except Exception as error:
                clear_result["error"] = type(error).__name__ + ":" + str(error)[:160]
            finally:
                account.close()

        def sender():
            account = bot.open_profile(path, key)
            try:
                store = account.store
                barrier.wait(timeout=15)
                stamp = int(time.time()) + 2
                payload = {
                    "message_id": 800001, "business_connection_id": "abc",
                    "date": stamp, "text": "Проверь сервер завтра",
                    "from": {"id": 1},
                    "chat": {"id": 1, "type": "private", "first_name": "Тест"},
                }
                with store.db:
                    bot.handle(store, {"business_message": payload}, None, None,
                               received_at=stamp)
                send_result["ok"] = True
            except Exception as error:
                send_result["error"] = type(error).__name__ + ":" + str(error)[:160]
            finally:
                account.close()

        t1 = threading.Thread(target=clearer)
        t2 = threading.Thread(target=sender)
        t1.start(); t2.start(); t1.join(timeout=60); t2.join(timeout=60)
        details = {"clear": clear_result, "send": send_result}
        if t1.is_alive() or t2.is_alive():
            errors.append("thread timeout")
        if "error" in clear_result or "error" in send_result:
            errors.append("thread error")
        # clear must be linearizable: no duplicates; any surviving task is the new one
        with fixture.store.db:
            rows = fixture.store.memory.rows(11, include_other=True)
        active = [r for r in rows if r.get("status") in ("PENDING", "SCHEDULED", "NEEDS_CONFIRMATION")]
        bodies = [r.get("body") for r in active]
        if len(bodies) != len(set(bodies)):
            errors.append("duplicate tasks after concurrent clear/message")
        if any("Синтетическая задача" in (b or "") for b in bodies):
            errors.append("old task survived concurrent clear")
        details["surviving_tasks"] = len(active)
        details["archive_messages"] = fixture.store.db.execute("SELECT count(*) FROM ja_messages").fetchone()[0]
        if details["archive_messages"] < 1:
            errors.append("new message not archived")
    finally:
        fixture.close()
    return {"scenario": "concurrent_message_during_clear", "status": "PASS" if not errors else "FAIL",
            "errors": errors, "details": details}


def run():
    started = time.monotonic()
    results = []
    counts = []
    for count in (0, 1, 10, 100, 1000):
        fixture = RuntimeFixture(now=int(time.time()))
        try:
            try:
                row = check_count(fixture, count)
            except Exception as error:
                row = {"count": count, "status": "FAIL",
                       "errors": [type(error).__name__ + ": " + str(error)[:200]]}
            counts.append(row)
            results.append({"id": f"MASS-COUNT-{count:04d}", **row})
        finally:
            fixture.close()
    for name, fn in (
        ("cancel_and_p0", check_cancel_and_p0),
        ("restart_and_rollback", check_restart_and_rollback),
        ("boundary_and_archive", check_boundary_and_archive),
        ("concurrent_message", check_concurrent_message),
    ):
        try:
            result = fn()
        except Exception as error:
            result = {"scenario": name, "status": "FAIL",
                      "errors": [type(error).__name__ + ": " + str(error)[:200]],
                      "trace": traceback.format_exc()[-800:]}
        results.append({"id": name, **result})
    passed = sum(r["status"] == "PASS" for r in results)
    return {
        "format": 1,
        "suite": "TASKS-CLEAR-MASS-256",
        "synthetic_only": True,
        "release": "2.5.6 RC",
        "seconds": round(time.monotonic() - started, 3),
        "counts": counts,
        "scenarios": results,
        "passed": passed,
        "total": len(results),
        "failed": len(results) - passed,
        "result": "PASS" if passed == len(results) else "FAIL",
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = run()
    text = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "scenarios"}, ensure_ascii=False))
    for row in report["scenarios"]:
        if row["status"] != "PASS":
            print(row["id"], row.get("errors"), row.get("details", ""), flush=True)
    raise SystemExit(report["result"] != "PASS")


if __name__ == "__main__":
    main()
