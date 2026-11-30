"""Explicit independently specified temporal cases, not self-derived labels."""

from datetime import datetime
from zoneinfo import ZoneInfo
from pathlib import Path
import sys, json

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from journal_nlp import temporal

root = Path(__file__).resolve().parents[1]
zone = ZoneInfo("Europe/Moscow")
stamp = int(datetime(2026, 11, 30, 8, tzinfo=zone).timestamp())
cases = [
    ("через минуту", "exact", "2026-11-30 08:01"),
    ("через пять минут", "exact", "2026-11-30 08:05"),
    ("через десять минут", "exact", "2026-11-30 08:10"),
    ("через полчаса", "exact", "2026-11-30 08:30"),
    ("через час", "exact", "2026-11-30 09:00"),
    ("через два часа", "exact", "2026-11-30 10:00"),
    ("через неделю", "exact", "2026-12-07 08:00"),
    ("через несколько дней", "unknown", None),
    ("сегодня", "day", "2026-11-30 09:00"),
    ("завтра", "day", "2026-12-01 09:00"),
    ("послезавтра", "day", "2026-12-02 09:00"),
    ("в понедельник", "day", "2026-11-30 09:00"),
    ("во вторник", "day", "2026-12-01 09:00"),
    ("в пятницу", "day", "2026-12-04 09:00"),
    ("на выходных", "day", "2026-12-05 09:00"),
    ("на следующей неделе", "day", "2026-12-07 09:00"),
    ("до конца месяца", "day", "2026-11-30 09:00"),
    ("в начале следующего месяца", "day", "2026-12-01 09:00"),
    ("15 декабря", "day", "2026-12-15 09:00"),
    ("до 15 декабря", "day", "2026-12-15 09:00"),
    ("не позднее 15 декабря", "day", "2026-12-15 09:00"),
    ("в 17:00", "exact", "2026-11-30 17:00"),
    ("к пяти вечера", "deadline", "2026-11-30 17:00"),
    ("до обеда", "approximate", "2026-11-30 12:00"),
    ("после обеда", "approximate", "2026-11-30 14:00"),
    ("утром", "approximate", "2026-11-30 09:00"),
    ("днём", "approximate", "2026-11-30 12:00"),
    ("вечером", "approximate", "2026-11-30 18:00"),
    ("после работы", "unknown", None),
    ("после пар", "unknown", None),
    ("до конца дня", "approximate", "2026-11-30 23:00"),
    ("завтра после обеда", "approximate", "2026-12-01 14:00"),
    ("в пятницу к шести", "unknown", None),
    ("через два дня вечером", "approximate", "2026-12-02 18:00"),
    ("до следующего понедельника", "day", "2026-12-07 09:00"),
    ("сегодня после 18:00", "interval", "2026-11-30 18:00"),
    ("31.02.2027 в 18:00", "invalid", None),
    ("завтра в 25:00", "invalid", None),
    ("в 18:77", "invalid", None),
    ("в 18:00 или 19:00", "ambiguous", None),
    ("Купи молоко", "none", None),
]
results = []
for text, precision, clock in cases:
    value = temporal(text, stamp)
    actual = (
        datetime.fromtimestamp(value.due, zone).strftime("%Y-%m-%d %H:%M")
        if value.due
        else None
    )
    results.append(
        {
            "text": text,
            "expected_precision": precision,
            "expected_clock": clock,
            "actual_precision": value.precision,
            "actual_clock": actual,
            "pass": value.precision == precision and actual == clock,
        }
    )
report = {
    "synthetic_only": True,
    "base_local": "2026-11-30 08:00 Europe/Moscow",
    "total": len(results),
    "pass": sum(r["pass"] for r in results),
    "fail": sum(not r["pass"] for r in results),
    "results": results,
}
(root / "nlp/temporal-evaluation-v1.json").write_text(
    json.dumps(report, ensure_ascii=False, indent=2) + "\n"
)
print("Temporal", report["pass"], "/", report["total"])
print(json.dumps([r for r in results if not r["pass"]], ensure_ascii=False))
raise SystemExit(bool(report["fail"]))
