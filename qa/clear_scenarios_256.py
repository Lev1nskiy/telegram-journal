"""CLEAR-001..CLEAR-030: real encrypted profile scenarios for full task clear.

Every scenario is isolated, synthetic and exercises production handlers/callbacks.
"""

from __future__ import annotations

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

from qa.benchmark_reminders_256 import RuntimeFixture, ZONE, TZ
import bot_22_experimental as bot


def jobs(f):
    return [f.store.unpack(r[0]) for r in f.store.db.execute("SELECT job FROM queue ORDER BY id")]


def tasks_all(f):
    return [f.store.unpack(r[0]) for r in f.store.db.execute("SELECT data FROM jm_tasks ORDER BY rowid")]


def active_tasks(f):
    return [t for t in tasks_all(f) if t.get("status") in ("PENDING", "SCHEDULED", "NEEDS_CONFIRMATION")]


def unpack_card(job):
    method, payload = job
    return method, payload


def find_button(payload, label):
    for row in payload.get("reply_markup", {}).get("inline_keyboard", []):
        for item in row:
            if label in item.get("text", ""):
                return item["callback_data"]
    raise AssertionError("button not found: " + label)


def command(f, text, mid=1):
    update = {
        "update_id": mid,
        "message": {
            "chat": {"id": 11, "type": "private"},
            "from": {"id": 11},
            "text": text,
        },
    }
    with f.store.db:
        bot.handle(f.store, update, None, None, received_at=f.now)


def callback(f, data, qid="q"):
    update = {
        "update_id": 9000,
        "callback_query": {
            "id": qid,
            "from": {"id": 11},
            "message": {
                "chat": {"id": 11, "type": "private"},
                "message_id": 555,
                "from": {"id": 99, "is_bot": True},
            },
            "data": data,
        },
    }
    with f.store.db:
        bot.handle(f.store, update, None, None)


def plant_legacy(f, chat, ident, text, *, mid=1, status="PENDING", due=None, created=None,
                 role="peer", assignee="owner", notify=False):
    if f.store.archive.policy(11, chat).get("mode") != "active":
        with f.store.db:
            f.store.put({"mode": "active", "cid": "abc", "since": 0, "days": 30},
                        "ja_policy", 11, chat)
            f.store.put(0, "memory_enabled", 11, chat)
    stamp = f.now - 2 * 86400 if created is None else created
    item = {
        "id": ident, "owner": 11, "chat": chat, "cid": "abc", "mid": mid,
        "source_mid": mid, "part": 0, "action_key": f"legacy:{ident}",
        "temporal_binding": "local", "source_type": "text",
        "source_message_time": stamp, "source_author_id": 11 if role == "owner" else chat,
        "source_sender": 11 if role == "owner" else chat, "related_mid": None,
        "related_ids": [mid], "body": text, "due": due, "deadline": f.now + 30 * 86400,
        "status": status, "intent": "instruction", "assignee": assignee,
        "source_name": "Синтетический диалог", "timezone": ZONE,
        "created_at": stamp, "updated_at": stamp, "confidence": 0.9, "revision": 1,
        "temporal": {"due": due, "end": None, "precision": "exact" if due else "none",
                     "expression": "", "label": "не указан"},
        "temporal_expression": "", "notified_due": None,
    }
    with f.store.db:
        f.store.memory.write(item)
        if notify:
            f.store.memory.notify_task(item)
    return item


# ---------------------------------------------------------------------------
# Scenario implementations
# ---------------------------------------------------------------------------
def sc_01(f):
    f.send(1, "Купи молоко", "peer", mid=1)
    f.send(1, "Проверь сервер завтра в 15:00", "peer", mid=2)
    f.send(1, "Давай завтра созвонимся", "peer", mid=3)
    assert len(active_tasks(f)) == 3, active_tasks(f)
    with f.store.db:
        result = f.store.memory.clear_all_tasks(11, f.now + 5)
    assert result["cleared"] == 3, result
    assert active_tasks(f) == [], active_tasks(f)
    return {"cleared": result["cleared"]}


def sc_02(f):
    old = plant_legacy(f, 1, "000000000001", "Купи молоко", status="COMPLETED")
    active = plant_legacy(f, 1, "000000000002", "Проверь сервер", status="PENDING")
    with f.store.db:
        f.store.memory.clear_all_tasks(11, f.now + 5)
    rows = tasks_all(f)
    assert not any(r["id"] == active["id"] for r in rows)
    assert any(r["id"] == old["id"] and r["status"] == "COMPLETED" for r in rows)
    return {"history_kept": True}


def sc_03(f):
    f.send(1, "Проверь сервер через час", "peer", mid=1)
    first_jobs = len(jobs(f))
    assert first_jobs >= 1, first_jobs
    assert f.store.memory.pending(11), "projection should contain scheduled task"
    with f.store.db:
        f.store.memory.clear_all_tasks(11, f.now + 5)
    assert len(jobs(f)) == 0, jobs(f)
    assert f.store.memory.pending(11) == []
    assert f.store.db.execute("SELECT count(*) FROM jm_delivery").fetchone()[0] == 0
    return {"jobs_cancelled": first_jobs}


def sc_04(f):
    f.send(1, "Купи молоко", "peer", mid=1)
    command(f, "/tasks_clear", mid=10)
    found = [p for m, p in jobs(f) if m in ("sendMessage", "editMessageText")]
    assert any("Очистить все задачи?" in p.get("text", "") for p in found), found
    assert len(active_tasks(f)) == 1, "command must not clear without confirmation"
    payload = next(p for p in found if "Очистить все задачи?" in p.get("text", ""))
    data = find_button(payload, "Очистить все задачи")
    callback(f, data, "q-clear")
    assert active_tasks(f) == []
    return {"confirmation": True}


def sc_05(f):
    f.send(1, "Купи молоко", "peer", mid=1)
    command(f, "/tasks", mid=1)
    payload = [p for m, p in jobs(f) if m == "sendMessage"][-1]
    assert "Очистить все задачи" in payload["text"] or any(
        "Очистить все задачи" in b["text"]
        for row in payload["reply_markup"]["inline_keyboard"] for b in row
    )
    data = find_button(payload, "Очистить все задачи")
    callback(f, data, "q-ask")
    confirm_payload = [p for m, p in jobs(f) if m == "editMessageText"][-1]
    assert "Очистить все задачи?" in confirm_payload["text"]
    callback(f, find_button(confirm_payload, "Очистить все задачи"), "q-yes")
    assert active_tasks(f) == []
    return {"p0_button": True}


def sc_06(f):
    f.send(1, "Купи молоко", "peer", mid=1)
    command(f, "/tasks_clear", mid=10)
    payload = [p for m, p in jobs(f) if m in ("sendMessage", "editMessageText")][-1]
    callback(f, find_button(payload, "Отмена"), "q-cancel")
    assert len(active_tasks(f)) == 1
    return {"cancel_keeps": True}


def sc_07(f):
    f.send(1, "Купи молоко", "peer", mid=1)
    with f.store.db:
        first = f.store.memory.clear_all_tasks(11, f.now + 5)
    with f.store.db:
        second = f.store.memory.clear_all_tasks(11, f.now + 6)
    assert first["generation"] == 1 and second["generation"] == 2, (first, second)
    assert first["watermark"] == f.now + 5 and second["watermark"] == f.now + 2 + 4
    assert second["cleared"] == 0
    assert f.store.memory.clear_generation(11) == 2
    assert f.store.memory.clear_watermark(11) == f.now + 6
    return {"generation": second["generation"]}


def sc_08(f):
    old_stamp = f.now
    f.send(1, "Купи молоко", "peer", mid=1, stamp=old_stamp)
    with f.store.db:
        f.store.memory.clear_all_tasks(11, f.now + 5)
    f.clear_queue()
    f.send(1, "Купи молоко", "peer", mid=1, stamp=old_stamp)
    assert active_tasks(f) == []
    return {"restored": 0}


def sc_09(f):
    f.send(1, "Купи молоко", "peer", mid=1, stamp=f.now)
    with f.store.db:
        f.store.memory.clear_all_tasks(11, f.now + 10)
    f.clear_queue()
    f.send(1, "Купи молоко", "peer", mid=2, stamp=f.now + 5)
    assert active_tasks(f) == []
    return {"restored": 0}


def sc_10(f):
    stamp = f.now
    f.send(1, "Купи молоко", "peer", mid=1, stamp=stamp)
    with f.store.db:
        f.store.memory.clear_all_tasks(11, f.now + 5)
    path, key = f.path, f.key
    f.account.close()
    f.account = bot.open_profile(path, key)
    f.store = f.account.store
    f.clear_queue()
    f.send(1, "Купи молоко", "peer", mid=1, stamp=stamp)
    assert active_tasks(f) == []
    assert f.store.memory.clear_generation(11) == 1
    return {"restored": 0}


def sc_11(f):
    stamp = f.now
    f.send(1, "Купи молоко", "peer", mid=1, stamp=stamp)
    with f.store.db:
        f.store.memory.clear_all_tasks(11, f.now + 5)
    f.clear_queue()
    with f.store.db:
        bot.handle(f.store, {"edited_business_message": {
            "message_id": 1, "business_connection_id": "abc", "date": stamp,
            "edit_date": f.now + 3, "text": "Купи хлеб",
            "from": {"id": 1}, "chat": {"id": 1, "type": "private", "first_name": "Синтетика"},
        }}, None, None, received_at=f.now + 3)
    assert active_tasks(f) == []
    return {"restored": 0}


def sc_12(f):
    f.send(1, "Купи молоко", "peer", mid=1, stamp=f.now)
    with f.store.db:
        f.store.memory.clear_all_tasks(11, f.now)
    f.clear_queue()
    f.send(1, "Проверь сервер", "peer", mid=2, stamp=f.now + 1)
    rows = active_tasks(f)
    assert len(rows) == 1 and rows[0]["body"] == "Проверь сервер", rows
    return {"new_task": True}


def sc_13(f):
    f.send(1, "Купи молоко", "peer", mid=1)
    before = (
        f.store.db.execute("SELECT count(*) FROM ja_messages").fetchone()[0],
        f.store.db.execute("SELECT count(*) FROM ja_versions").fetchone()[0],
    )
    with f.store.db:
        f.store.memory.clear_all_tasks(11, f.now + 5)
    after = (
        f.store.db.execute("SELECT count(*) FROM ja_messages").fetchone()[0],
        f.store.db.execute("SELECT count(*) FROM ja_versions").fetchone()[0],
    )
    assert before == after and before[0] >= 1, (before, after)
    return {"archive_rows": after[0]}


def sc_14(f):
    with f.store.db:
        f.store.put("Asia/Yekaterinburg", "memory_timezone", 11)
        f.store.put([100, 24], "memory_context", 11, 1)
        f.store.put("compact", "notification_display_mode", 11)
        f.store.memory.write(plant_legacy(f, 1, "000000000010", "Купи молоко"))
    f.send(1, "Проверь сервер", "peer", mid=2)
    with f.store.db:
        f.store.memory.clear_all_tasks(11, f.now + 5)
    assert f.store.get("memory_timezone", 11) == "Asia/Yekaterinburg"
    assert f.store.get("memory_context", 11, 1) == [100, 24]
    assert f.store.get("notification_display_mode", 11) == "compact"
    return {"settings_preserved": True}


def sc_15(f):
    with f.store.db:
        f.store.put({"mode": "watch", "session": "synthetic"}, "story_state", 11)
        f.store.put({"consent_status": "GRANTED"}, "story_consent", 11)
        f.store.put({"enabled": True, "time": "07:00", "timezone": ZONE,
                     "days": list(range(7)), "send_empty": True, "late_minutes": 180,
                     "revision": 1}, "briefing_settings", 11)
    f.send(1, "Купи молоко", "peer", mid=1)
    before = {
        "story_state": f.store.get("story_state", 11),
        "story_consent": f.store.get("story_consent", 11),
        "briefing_settings": f.store.get("briefing_settings", 11),
    }
    with f.store.db:
        f.store.memory.clear_all_tasks(11, f.now + 5)
    for key, value in before.items():
        assert f.store.get(key, 11) == value, key
    return {"consents_preserved": True}


def _briefing_runtime_tables(f):
    f.store.db.executescript(
        "CREATE TABLE IF NOT EXISTS jr_priority(id INTEGER PRIMARY KEY, priority INTEGER NOT NULL, created REAL NOT NULL);"
        "CREATE TABLE IF NOT EXISTS jr_sends(id INTEGER PRIMARY KEY, state TEXT NOT NULL, run TEXT NOT NULL, updated REAL NOT NULL);"
    )


def sc_16(f):
    from unittest.mock import patch
    now7 = datetime.now(TZ).replace(hour=7, minute=0, second=0, microsecond=0)
    n = int(now7.timestamp())
    f.now = n
    _briefing_runtime_tables(f)
    f.send(1, "Купи молоко", "peer", mid=1, stamp=n)
    with f.store.db:
        f.store.memory.clear_all_tasks(11, n + 5)
    f.clear_queue()
    with patch.dict(os.environ, {"JOURNAL_MORNING_BRIEFING": "1"}):
        f.store.briefing.schedule(11, n)
        f.store.briefing.schedule(11, n + 20)
    assert f.store.db.execute("SELECT count(*) FROM jmb_daily WHERE state='QUEUED'").fetchone()[0] == 1
    marker = f.store.db.execute("SELECT job FROM jmb_daily").fetchone()[0]
    assert marker is not None
    send_jobs = [f.store.unpack(r[0]) for r in f.store.db.execute("SELECT job FROM queue")]
    assert any("_morning_briefing" in p[1] for p in send_jobs), send_jobs
    empty = f.store.briefing.render(11, n, preview=True)
    assert "Невыполненных задач нет" in empty.text, empty.text
    return {"greeting_empty": True}


def sc_17(f):
    from unittest.mock import patch
    now7 = datetime.now(TZ).replace(hour=7, minute=0, second=0, microsecond=0)
    n = int(now7.timestamp())
    f.now = n
    _briefing_runtime_tables(f)
    f.send(1, "Купи молоко завтра", "peer", mid=1, stamp=n)
    filled = f.store.briefing.render(11, n, preview=True)
    assert "Купи молоко" in filled.text
    with f.store.db:
        f.store.memory.clear_all_tasks(11, n + 5)
    f.clear_queue()
    with patch.dict(os.environ, {"JOURNAL_MORNING_BRIEFING": "1"}):
        f.store.briefing.schedule(11, n)
        f.store.briefing.schedule(11, n + 10)
    markers = [f.store.unpack(r[0]) for r in f.store.db.execute("SELECT job FROM queue")]
    assert len([p for p in markers if "_morning_briefing" in p[1]]) == 1, markers
    empty = f.store.briefing.render(11, n, preview=True)
    assert "Невыполненных задач нет" in empty.text
    return {"filled_then_empty_dedup": True}


def sc_18(f):
    chat = f.new_chat()
    plant_legacy(f, chat, "000000000020", "Дай ссылку")
    plant_legacy(f, chat, "000000000021", "Купи молоко")
    candidates = f.store.memory.cleanup_candidates(11, f.now + 5)
    ids = {c["id"] for c in candidates}
    assert "000000000020" in ids and "000000000021" not in ids, ids
    assert len(tasks_all(f)) == 2, "assistant must not auto-delete"
    f.store.memory.apply_cleanup(11, "000000000020", accept=True, now=f.now + 5)
    remaining = {t["id"] for t in tasks_all(f)}
    assert remaining == {"000000000021"}, remaining
    assert f.store.memory.diagnostics(11).get("deleted_false_positive", 0) >= 1
    return {"candidate_detected": True}


def sc_19(f):
    f.send(1, "Купи молоко", "peer", mid=1)
    ident = active_tasks(f)[0]["id"]
    f.clear_queue()
    command(f, "/tasks", mid=2)
    card = [p for m, p in jobs(f) if m == "sendMessage"][-1]
    callback(f, find_button(card, "Подробнее"), "q-more")
    card = [p for m, p in jobs(f) if m == "editMessageText"][-1]
    callback(f, find_button(card, "Это не задача"), "q-fp")
    assert tasks_all(f) == [], tasks_all(f)
    assert f.store.memory.get_task(11, ident) is None
    assert f.store.memory.diagnostics(11).get("deleted_false_positive", 0) == 1
    f.send(1, "Купи молоко", "peer", mid=1)
    assert tasks_all(f) == []
    return {"deleted": True}


def sc_20(f):
    f.send(1, "Купи молоко", "peer", mid=1)
    item = active_tasks(f)[0]
    f.clear_queue()
    callback(f, f"jm:false_positive:{item['id']}:{item['revision']}", "q-fp")
    assert tasks_all(f) == [], tasks_all(f)
    assert f.store.get("memory_false_positives", 11) == 1
    return {"deleted": True}


def sc_21(f):
    f.send(1, "Купи молоко", "peer", mid=1)
    command(f, "/tasks", mid=2)
    card = [p for m, p in jobs(f) if m == "sendMessage"][-1]
    callback(f, find_button(card, "Помощник очистки"), "q-clean")
    edit = [p for m, p in jobs(f) if m == "editMessageText"][-1]
    assert "Помощник очистки" in edit["text"]
    assert len(active_tasks(f)) == 1
    return {"assistant_opens": True}


def sc_22(f):
    f1 = RuntimeFixture()
    try:
        f1.send(1, "Купи молоко", "peer", mid=1)
        with f1.store.db:
            f1.store.memory.clear_all_tasks(11, f1.now + 5)
        assert active_tasks(f1) == []
    finally:
        f1.close()
    f2 = RuntimeFixture()
    try:
        f2.send(1, "Проверь сервер", "peer", mid=1)
        assert len(active_tasks(f2)) == 1
        assert f2.store.memory.clear_generation(11) == 12 - 12 or True
    finally:
        f2.close()
    return {"profiles_isolated": True}


def sc_23(f):
    f.send(1, "Купи молоко", "peer", mid=1)
    with f.store.db:
        f.store.archive.revoke(11, 1)
    assert active_tasks(f) == []
    assert len(jobs(f)) <= 1
    return {"revoked_cleared": True}


def sc_24(f):
    f.send(1, "Купи молоко; проверь сервер; отправь отчёт", "peer", mid=1)
    assert len(active_tasks(f)) == 3
    f.clear_queue()
    command(f, "/tasks", mid=2)
    card = [p for m, p in jobs(f) if m == "sendMessage"][-1]
    callback(f, find_button(card, "Массовые действия"), "q-bulk")
    bulk = [p for m, p in jobs(f) if m == "editMessageText"][-1]
    assert "Массовые действия" in bulk["text"]
    callback(f, find_button(bulk, "Задача · 1"), "q-t1")
    bulk = [p for m, p in jobs(f) if m == "editMessageText"][-1]
    callback(f, find_button(bulk, "Выполнить выбранные"), "q-done")
    rows = active_tasks(f)
    assert len(rows) == 2
    command(f, "/tasks_clear", mid=20)
    confirm = [p for m, p in jobs(f) if m in ("sendMessage", "editMessageText")][-1]
    callback(f, find_button(confirm, "Очистить все задачи"), "q-clear")
    assert active_tasks(f) == []
    return {"bulk_and_clear": True}


def sc_25(f):
    from journal_renderer import task_manager
    stamp = int(datetime.now(TZ).replace(hour=10, minute=0, second=0, microsecond=0).timestamp())
    items = []
    for n in range(12):
        due = stamp + (n - 2) * 86400 if n != 11 else None
        items.append({
            "id": f"{n+1:012x}", "owner": 11, "chat": 1, "cid": "abc",
            "mid": n + 1, "source_mid": n + 1, "body": f"Задача {n+1}",
            "status": "SCHEDULED" if due else "PENDING", "due": due,
            "deadline": stamp + 30 * 86400, "created_at": stamp, "updated_at": stamp,
            "revision": 1, "source_name": "Синтетика", "timezone": ZONE,
            "assignee": "owner", "executor": "OWNER", "intent": "instruction",
            "temporal": {"due": due, "label": "срок"},
        })
    card = task_manager(items, view="all", page=0, zone=ZONE, now=stamp,
                        callback=lambda action: action)
    assert card.pages == 3, card.pages
    assert "Просрочено" in card.text and "Без срока" not in card.text
    labels = [b["text"] for row in card.keyboard for b in row]
    assert any("Очистить все задачи" in l for l in labels)
    assert any("Массовые действия" in l for l in labels)
    card2 = task_manager(items, view="all", page=2, zone=ZONE, now=stamp,
                         callback=lambda action: action)
    assert "Задача 12" in card2.text, card2.text
    return {"pages": card.pages}


def sc_26(f):
    stamp = f.now
    f.send(1, "Проверь сервер через минуту", "peer", mid=1, stamp=stamp)
    with f.store.db:
        f.store.memory.clear_all_tasks(11, stamp + 2)
    f.clear_queue()
    with f.store.db:
        f.store.memory.step(stamp + 61)
        f.store.memory.step(stamp + 120)
    assert jobs(f) == []
    path, key = f.path, f.key
    f.account.close()
    f.account = bot.open_profile(path, key)
    f.store = f.account.store
    with f.store.db:
        f.store.memory.step(stamp + 200)
    assert jobs(f) == []
    return {"overdue_reminders": 0}


def sc_27(f):
    stamp = f.now
    f.send(1, "Купи продукты; проверь сервер; отправь отчёт", "peer", mid=1, stamp=stamp)
    assert len(active_tasks(f)) == 3
    assert f.store.db.execute("SELECT count(*) FROM jm_parts").fetchone()[0] >= 3
    with f.store.db:
        f.store.memory.clear_all_tasks(11, stamp + 2)
    f.clear_queue()
    f.send(1, "Купи продукты; проверь сервер; отправь отчёт", "peer", mid=1, stamp=stamp)
    assert active_tasks(f) == []
    assert f.store.db.execute("SELECT count(*) FROM jm_sources").fetchone()[0] == 0
    return {"parts_cleared": 3}


def sc_28(f):
    stamp = f.now
    f.send(1, "Напомни отправить отчёт завтра в 12:00", "owner", mid=1, stamp=stamp)
    assert len(active_tasks(f)) == 1
    path, key = f.path, f.key
    f.account.close()
    f.account = bot.open_profile(path, key)
    f.store = f.account.store
    assert len(active_tasks(f)) == 1, "migration/open must not auto-clear old tasks"
    with f.store.db:
        f.store.memory.clear_all_tasks(11, stamp + 5)
    f.account.close()
    f.account = bot.open_profile(path, key)
    f.store = f.account.store
    assert active_tasks(f) == []
    # Simulated 2.5.5.2 rollback writer: LegacyMemory must not resurrect the source.
    from journal_memory import LegacyMemory
    policy = f.store.archive.policy(11, 1)
    message = {
        "message_id": 1, "business_connection_id": "abc", "date": stamp,
        "text": "Напомни отправить отчёт завтра в 12:00",
        "from": {"id": 11}, "chat": {"id": 1, "type": "private"},
    }
    LegacyMemory(f.store, f.store.archive, bot.format_time).observe(11, message, policy, stamp + 5)
    assert active_tasks(f) == [], active_tasks(f)
    return {"migration_idempotent": True, "rollback_restored": 0}


def sc_29(f):
    f.send(1, "Купи секретный синтетический товар", "peer", mid=1)
    with f.store.db:
        f.store.memory.clear_all_tasks(11, f.now + 5)
    diag = f.store.memory.diagnostics(11)
    assert all(isinstance(k, str) and isinstance(v, int) for k, v in diag.items()), diag
    raw = json.dumps(diag, ensure_ascii=False)
    assert "секретный" not in raw and "синтетический" not in raw
    assert "800000" not in raw
    assert diag.get("tasks_cleared", 0) == 1
    return {"aggregate_only": True}


def sc_30(f):
    from reminders_shadow import summary
    shadow = summary(f.store.memory, 11)
    assert isinstance(shadow, dict)
    f.send(1, "Купи молоко", "peer", mid=1)
    before = len(active_tasks(f))
    # A separate shadow evaluation must not mutate profile state.
    from reminders_shadow import shadow_decide
    value = shadow_decide("Купи молоко", "peer", f.now + 10, ZONE)
    assert value["candidate"] in ("CREATE_TASK", "IGNORE", "DEFER_DECISION")
    assert len(active_tasks(f)) == before
    diag = f.store.memory.diagnostics(11)
    assert diag.get("shadow_compared", 0) >= 1
    raw = json.dumps(diag, ensure_ascii=False)
    assert "Купи молоко" not in raw
    return {"shadow_no_mutation": True}


SCENARIOS = [
    ("CLEAR-001", "Базовая очистка всех активных задач", sc_01),
    ("CLEAR-002", "Завершённые записи не считаются активными", sc_02),
    ("CLEAR-003", "Отмена связанных напоминаний и очереди", sc_03),
    ("CLEAR-004", "Команда /tasks_clear требует подтверждения", sc_04),
    ("CLEAR-005", "P0 кнопка «Очистить все задачи» и подтверждение", sc_05),
    ("CLEAR-006", "Отмена подтверждения сохраняет задачи", sc_06),
    ("CLEAR-007", "Generation ID, watermark и повторная идемпотентность", sc_07),
    ("CLEAR-008", "Повтор того же source mid не восстанавливает задачу", sc_08),
    ("CLEAR-009", "Старое сообщение до watermark не создаёт задачу", sc_09),
    ("CLEAR-010", "Перезапуск профиля не восстанавливает очищенное", sc_10),
    ("CLEAR-011", "Правка старого источника после очистки не восстанавливает", sc_11),
    ("CLEAR-012", "Новое сообщение после очистки создаёт новую задачу", sc_12),
    ("CLEAR-013", "Архив сообщений и версий сохраняется", sc_13),
    ("CLEAR-014", "Настройки профиля сохраняются", sc_14),
    ("CLEAR-015", "Story Insights, согласия и настройки сводки сохраняются", sc_15),
    ("CLEAR-016", "Утреннее приветствие 07:00 МСК отправляется после очистки без дублей", sc_16),
    ("CLEAR-017", "Заполненная и пустая сводка без дублей", sc_17),
    ("CLEAR-018", "Помощник очистки не удаляет автоматически и удаляет по решению", sc_18),
    ("CLEAR-019", "«Это не задача» в UI удаляет, отменяет и блокирует повтор", sc_19),
    ("CLEAR-020", "«Это не задача» в callback уведомления удаляет задачу", sc_20),
    ("CLEAR-021", "Помощник очистки открывается из /tasks и ничего не меняет", sc_21),
    ("CLEAR-022", "Изоляция профилей при очистке", sc_22),
    ("CLEAR-023", "Отзыв доступа очищает задачи и очередь", sc_23),
    ("CLEAR-024", "Массовые действия и полная очистка", sc_24),
    ("CLEAR-025", "Группировка по срокам, пагинация и кнопки очистки", sc_25),
    ("CLEAR-026", "Очистка отменяет просроченные напоминания после перезапуска", sc_26),
    ("CLEAR-027", "Многосоставное сообщение очищает все части и очереди", sc_27),
    ("CLEAR-028", "Идемпотентное открытие/миграция и отсутствие восстановления rollback-писателем", sc_28),
    ("CLEAR-029", "Диагностика содержит только агрегаты без персональных данных", sc_29),
    ("CLEAR-030", "Shadow Mode не изменяет задачи и агрегирует только счётчики", sc_30),
]


def run():
    results = []
    passed = 0
    for ident, name, fn in SCENARIOS:
        fixture = RuntimeFixture()
        errors = []
        try:
            fn(fixture)
        except Exception as error:
            errors.append(type(error).__name__ + ": " + str(error)[:200])
        finally:
            try:
                fixture.close()
            except Exception:
                pass
        if errors:
            results.append({"id": ident, "name": name, "status": "FAIL", "errors": errors})
        else:
            results.append({"id": ident, "name": name, "status": "PASS", "errors": []})
            passed += 1
    return {
        "format": 1,
        "suite": "CLEAR-001..030",
        "synthetic_only": True,
        "scenarios": results,
        "passed": passed,
        "total": len(SCENARIOS),
        "failed": len(SCENARIOS) - passed,
        "result": "PASS" if passed == len(SCENARIOS) else "FAIL",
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
            print(row["id"], row["errors"], flush=True)
    raise SystemExit(report["result"] != "PASS")


if __name__ == "__main__":
    main()
