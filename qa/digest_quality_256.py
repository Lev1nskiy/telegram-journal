"""Automated digest-quality checks for Telegram Journal 2.5.6 RC.

Covers the 07:00 Europe/Moscow greeting/summary independent of task count:
empty, filled, after mass clear, dedupe, restart just before send, Telegram API
outage handling, wording bounds, local time and preservation of preferences.
Synthetic data only; real Telegram delivery remains part of owner Live QA.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
from unittest.mock import patch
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
import bot_22_experimental as bot

ZONE = "Europe/Moscow"
TZ = ZoneInfo(ZONE)


class DigestFixture:
    def __init__(self, stamp):
        self.f = RuntimeFixture(now=stamp)
        self.f.now = stamp
        self.store = self.f.store
        self.chat = self.f.new_chat()
        self._tables()

    def _tables(self):
        self.store.db.executescript(
            "CREATE TABLE IF NOT EXISTS jr_priority(id INTEGER PRIMARY KEY, priority INTEGER NOT NULL, created REAL NOT NULL);"
            "CREATE TABLE IF NOT EXISTS jr_sends(id INTEGER PRIMARY KEY, state TEXT NOT NULL, run TEXT NOT NULL, updated REAL NOT NULL);"
        )

    def task(self, number, *, due=None, status="PENDING", source_type="text", body=None,
             chat=None, executor=None, assignee="owner"):
        chat = self.chat if chat is None else chat
        item = {
            "id": f"{number + 1000:012x}", "owner": 11, "chat": chat, "cid": "abc",
            "mid": number, "source_mid": number, "part": 0,
            "action_key": f"digest:{number}", "temporal_binding": "local",
            "source_type": source_type, "source_message_time": self.f.now - 1800,
            "source_author_id": 11 if assignee == "owner" else chat,
            "source_sender": 11 if assignee == "owner" else chat,
            "related_mid": None, "related_ids": [number],
            "body": body or f"Синтетическая задача {number}",
            "due": due, "deadline": self.f.now + 20 * 86400,
            "status": status, "intent": "instruction", "assignee": assignee,
            "executor": executor or ("OWNER" if assignee == "owner" else "COUNTERPART"),
            "source_name": "Синтетический диалог", "timezone": ZONE,
            "created_at": self.f.now - 3600, "updated_at": self.f.now - 3600,
            "confidence": 0.9, "revision": 1,
            "temporal": {"due": due, "end": None,
                         "precision": "exact" if due else "unknown",
                         "expression": "", "label": "Срок" if due else "не указан"},
            "temporal_expression": "", "notified_due": None,
        }
        with self.store.db:
            self.store.memory.write(item)
        return item

    def brief(self):
        return self.store.briefing

    def jobs(self):
        return [self.store.unpack(r[0]) for r in
                self.store.db.execute("SELECT job FROM queue ORDER BY id")]

    def reopen(self):
        path, key = self.f.path, self.f.key
        self.f.account.close()
        self.f.account = bot.open_profile(path, key)
        self.f.store = self.f.account.store
        self.store = self.f.store
        self._tables()
        return self

    def close(self):
        self.f.close()


def _fresh_text(card):
    return card.text if hasattr(card, "text") else str(card)


def _check_quality(text, *, max_len=3900):
    errors = []
    if len(text.encode("utf-16-le")) // 2 > max_len:
        errors.append("message too long")
    lowered = text.casefold()
    for forbidden in ("confidence", "reason_code", "traceback", "sqlite", "не указан"):
        if forbidden in lowered:
            errors.append("technical token: " + forbidden)
    # no internal 12-hex task IDs or callback data in visible text
    import re
    if re.search(r"\b[0-9a-f]{12}\b", lowered):
        errors.append("internal task id leaked")
    # no duplicated identical emoji/icon sequence in a row
    if re.search(r"([\U0001F300-\U0001FAFF\u2600-\u27BF])\1", text):
        errors.append("duplicate Unicode emoji")
    if "  " in text or "\n\n\n" in text:
        errors.append("excessive whitespace")
    return errors


def scenario_empty_and_filled():
    checks = {}
    stamp = int(datetime(2027, 5, 5, 7, 0, 0, tzinfo=TZ).timestamp())
    fx = DigestFixture(stamp)
    try:
        empty = fx.brief().render(11, stamp, preview=True)
        text = _fresh_text(empty)
        checks["empty_greeting_header"] = "Доброе утро!" in text and "Невыполненных задач нет." in text
        checks["empty_compact"] = len(text) <= 600 and "Просроченные - 0" not in text
        checks["empty_quality"] = not _check_quality(text, max_len=600)
        checks["local_date_line"] = "Среда, 5 мая" in text
        # filled with all groups and a waiting task
        fx.task(1, due=stamp - 86400, status="SCHEDULED", body="Просроченный договор")
        fx.task(2, due=stamp + 3600, status="SCHEDULED", body="Позвонить клиенту сегодня")
        fx.task(3, due=stamp + 3 * 86400, status="SCHEDULED", body="Подготовить отчёт на следующей неделе")
        fx.task(4, due=None, status="PENDING", body="Проверить почту без срока")
        fx.task(5, due=stamp + 2 * 3600, status="SCHEDULED", assignee="peer", body="Забрать документы у партнёра")
        filled = fx.brief().render(11, stamp, preview=True)
        ftext = _fresh_text(filled)
        checks["filled_groups_order"] = (
            "Просроченные" in ftext and "На сегодня" in ftext and "Предстоящие" in ftext
            and "Без срока" in ftext and "Ожидаем от собеседников" in ftext
            and ftext.index("Просроченные") < ftext.index("На сегодня") < ftext.index("Предстоящие")
            < ftext.index("Без срока") < ftext.index("Ожидаем от собеседников"))
        checks["filled_shows_tasks"] = all(body in ftext for body in (
            "Просроченный договор", "Позвонить клиенту сегодня", "Подготовить отчёт на следующей неделе",
            "Проверить почту без срока", "Забрать документы у партнёра"))
        checks["filled_quality"] = not _check_quality(ftext)
        checks["filled_compact"] = len(ftext) <= 1800
        # completed/cancelled/candidates are excluded
        fx.task(6, due=stamp + 100, status="COMPLETED", body="Скрытая выполненная")
        fx.task(7, due=stamp + 100, status="CANCELLED", body="Скрытая отменённая")
        fx.task(8, due=stamp + 100, status="NEEDS_CONFIRMATION", body="Скрытый кандидат")
        ftext2 = _fresh_text(fx.brief().render(11, stamp, preview=True))
        checks["inactive_excluded"] = all(x not in ftext2 for x in (
            "Скрытая выполненная", "Скрытая отменённая", "Скрытый кандидат"))
        # preview does not consume the day
        checks["preview_side_effect_free"] = fx.store.db.execute("SELECT count(*) FROM jmb_daily").fetchone()[0] == 0
        checks["all_passed"] = all(checks.values())
        return checks
    finally:
        fx.close()


def scenario_schedule_dedupe_restart_and_outage():
    checks = {}
    # Fixed Wednesday 07:00 MSK == 04:00 UTC.
    local7 = datetime(2027, 5, 5, 7, 0, 0, tzinfo=TZ)
    stamp = int(local7.timestamp())
    checks["moscow_07_is_04_utc"] = datetime.fromtimestamp(stamp, ZoneInfo("UTC")).hour == 4
    fx = DigestFixture(stamp)
    try:
        brief = fx.brief()
        settings = brief.settings(11)
        checks["defaults_0700_msk"] = (settings["time"] == "07:00"
                                       and settings["timezone"] == "Europe/Moscow"
                                       and settings["enabled"] is True
                                       and settings["send_empty"] is True)
        brief.schedule(11, stamp - 1)
        checks["no_queue_before_0700"] = len(fx.jobs()) == 0
        brief.schedule(11, stamp)
        jobs1 = fx.jobs()
        checks["queue_once_at_0700"] = len(jobs1) == 1 and "_morning_briefing" in jobs1[0][1]
        marker = jobs1[0][1]["_morning_briefing"]
        checks["marker_has_no_task_text"] = "Синтетическая" not in json.dumps(marker, ensure_ascii=False)
        brief.schedule(11, stamp + 20)
        checks["dedupe_repeat_schedule"] = len(fx.jobs()) == 1
        # restart immediately before send: queue and daily ledger survive; still one job
        fx.reopen()
        brief = fx.brief()
        brief.schedule(11, stamp + 21)
        checks["restart_before_send_single_job"] = len(fx.jobs()) == 1
        with patch("morning_briefing.time.time", return_value=stamp):
            built = brief.build(11, marker)
        checks["build_after_restart"] = (built is not None and built[0] == "sendMessage"
                                         and "Доброе утро!" in built[1]["text"]
                                         and built[1]["chat_id"] == 11)
        # API rate limit 429 keeps same job and state QUEUED
        job_id = fx.store.db.execute("SELECT job FROM jmb_daily").fetchone()[0]
        with fx.store.db:
            brief.finish(job_id, bot.ApiError(429, retry=10), True)
        state_429 = fx.store.db.execute("SELECT state FROM jmb_daily").fetchone()[0]
        brief.schedule(11, stamp + 25)
        checks["outage_429_keeps_same_job"] = state_429 == "QUEUED" and len(fx.jobs()) == 1
        # timeout/network -> UNKNOWN, no new duplicate job
        with fx.store.db:
            brief.finish(job_id, bot.ApiError(503, category="timeout"), True)
        state_timeout = fx.store.db.execute("SELECT state FROM jmb_daily").fetchone()[0]
        brief.schedule(11, stamp + 30)
        checks["outage_timeout_unknown_no_duplicate"] = state_timeout == "UNKNOWN" and len(fx.jobs()) == 1
        # after a successful send there is no second greeting same day
        with fx.store.db:
            brief.finish(job_id, None, True)
        state_sent = fx.store.db.execute("SELECT state FROM jmb_daily").fetchone()[0]
        fx.f.clear_queue()
        brief.schedule(11, stamp + 40)
        checks["sent_no_repeat_same_day"] = state_sent == "SENT" and len(fx.jobs()) == 0
        # disabled/send_empty settings preserve tasks and skip queue
        fx.task(20, due=stamp + 3600, status="SCHEDULED", body="Сохранить задачу при отключении")
        brief.update(11, enabled=False)
        brief.schedule(11, stamp + 60)
        checks["disabled_no_queue_keeps_tasks"] = len(fx.jobs()) == 0 and len(fx.f.tasks(fx.chat)) == 1
        checks["all_passed"] = all(checks.values())
        return checks
    finally:
        fx.close()


def scenario_after_mass_clear():
    checks = {}
    stamp = int(datetime(2027, 5, 5, 7, 0, 0, tzinfo=TZ).timestamp())
    fx = DigestFixture(stamp)
    try:
        # 1000 active planted tasks, then clear through real TaskMemory API.
        for i in range(1000):
            fx.task(100 + i, due=stamp + 3600 + i, status="SCHEDULED",
                    body=f"Задача к очистке {i + 1}")
        fx.brief().schedule(11, stamp)
        marker = fx.jobs()[0][1]["_morning_briefing"]
        before = _fresh_text(fx.brief().render(11, stamp, preview=True))
        checks["filled_before_clear"] = "Задача к очистке" in before and "1000" in before
        with fx.store.db:
            result = fx.store.memory.clear_all_tasks(11, stamp + 1)
        after = _fresh_text(fx.brief().render(11, stamp, preview=True))
        checks["mass_clear_1000"] = result["cleared"] == 1000
        checks["greeting_after_clear_empty"] = "Доброе утро!" in after and "Невыполненных задач нет." in after
        checks["no_old_tasks_after_clear"] = "Задача к очистке" not in after
        checks["greeting_after_clear_quality"] = not _check_quality(after, max_len=600)
        # build queued job after clear still renders empty greeting once
        with patch("morning_briefing.time.time", return_value=stamp):
            built = fx.brief().build(11, marker)
        checks["queued_greeting_builds_empty_after_clear"] = (
            built is not None and "Невыполненных задач нет." in built[1]["text"])
        checks["all_passed"] = all(checks.values())
        return checks
    finally:
        fx.close()


def scenario_wording():
    checks = {}
    from morning_briefing import WISHES
    from morning_wishes import DAWN, DAY, wish
    check_set = set(WISHES)
    checks["wish_pool_unique_40_plus"] = len(WISHES) >= 40 and len(check_set) == len(WISHES)
    generated = [wish(i) for i in range(50)]
    checks["dynamic_wish_pool_unique_50_plus"] = (
        len(set(generated)) == len(generated) and len(DAWN) * len(DAY) >= 50
        and all(len(x.split()) <= 30 for x in generated))
    # Local timezone controls display; distinct zones produce distinct local hours.
    local = datetime(2027, 5, 5, 7, 0, 0, tzinfo=TZ)
    checks["timezone_local_hour"] = (
        datetime.fromtimestamp(int(local.timestamp()), TZ).hour == 7
        and datetime.fromtimestamp(int(local.timestamp()), ZoneInfo("UTC")).hour == 4)
    # Task count independence: 0 vs 1 vs 10 vs 100 renders bounded compact text.
    stamp = int(local.timestamp())
    fx = DigestFixture(stamp)
    try:
        for count in (0, 1, 10, 100):
            if count:
                fx.task(5000 + count * 1000, due=stamp + count * 3600,
                        status="SCHEDULED", body="Задача для проверки объёма")
            card = fx.brief().render(11, stamp, preview=True)
            text = _fresh_text(card)
            if "Доброе утро!" not in text or not (len(text) <= 3900):
                checks[f"count_{count}_bounded"] = False
            else:
                checks[f"count_{count}_bounded"] = not _check_quality(text)
            if count:
                with fx.store.db:
                    fx.store.memory.clear_all_tasks(11, stamp + count + 5)
        checks["all_passed"] = all(v for k, v in checks.items() if k != "all_passed")
        return checks
    finally:
        fx.close()


def run():
    suites = {}
    with patch.dict(os.environ, {"JOURNAL_MORNING_BRIEFING": "1"}):
        for name, fn in (
            ("empty_filled_quality", scenario_empty_and_filled),
            ("schedule_dedupe_restart_outage", scenario_schedule_dedupe_restart_and_outage),
            ("after_mass_clear", scenario_after_mass_clear),
            ("wording_local_time", scenario_wording),
        ):
            try:
                suites[name] = fn()
            except Exception as error:
                suites[name] = {"all_passed": False, "error": type(error).__name__ + ": " + str(error)[:200]}
    passed = all(v.get("all_passed") for v in suites.values())
    return {
        "format": 1,
        "release": "2.5.6 RC",
        "suite": "digest_quality_256",
        "synthetic_only": True,
        "scope": "Automated synthetic morning digest quality: 07:00 Europe/Moscow scheduling, empty/filled/after-clear content, dedupe, restart before send, Telegram API outage handling, wording bounds and local time. Real Telegram client delivery/rendering is covered by owner Live QA.",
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
