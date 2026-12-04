"""Сравнение отбора архивных реплик до вызова модели, на синтетических диалогах."""

import argparse
from collections import defaultdict
from dataclasses import dataclass
import json
import os
from pathlib import Path
import platform
from statistics import mean
import subprocess
import sys
from time import perf_counter, time
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


@dataclass(frozen=True)
class Scenario:
    name: str
    current: str
    evidence: tuple[tuple[int, str], ...] = ()
    reply: int | None = None
    expired_topic: str = ""


SCENARIOS = (
    Scenario("near", "Смета нужна к обеду", ((33, "Проверь смета по стройке"),)),
    Scenario("middle", "Квитанция пригодится завтра", ((29, "Оригинальная квитанция лежит у курьера"),)),
    Scenario("ten", "Билеты отправим позже", ((25, "Билеты лежат в конверте"),)),
    Scenario("twenty", "Документы до среды", ((17, "Документы подписаны в офисе"),)),
    Scenario("thirty", "Шкаф нужен в пятницу", ((6, "Шкаф привезут после замера"),)),
    Scenario("double_target", "Фильтр и насос проверь завтра", ((12, "Фильтр для технической воды"), (26, "Насос для гидролинии"))),
    Scenario("reply_no_overlap", "Тогда только утром", ((21, "Отправь чертёж механику"),), 21),
    Scenario("reply_older_than_thirty", "Я возьму это завтра", ((1, "Проверь крепление ремня"),), 1),
    Scenario("reply_older_than_hour", "Тогда до обеда", ((2, "Отключи старый счётчик"),), 2),
    Scenario("topic_switch", "Где проход в обсерваторию"),
    Scenario("date_fragment_alone", "Около половины восьмого"),
    Scenario("age_cutoff", "Плакат готовить после обеда", expired_topic="Старый плакат для ярмарки"),
    Scenario("same_word_different_subject", "Лампа для микроскопа к обеду", ((18, "Лампа для микроскопа, треснувшая колба"), (28, "Лампа для тумбочки, синий абажур"))),
    Scenario("ambiguous_shared_term", "Ключ для архива передай вечером", ((13, "Ключ для архива ведомостей"), (24, "Ключ для двери на складе"))),
)
NOISE = (
    "В киоске закончился зелёный чай", "В поликлинике принимают по записи",
    "Керамический кружок уехал на экскурсию", "На лестнице покрасили перила",
    "Вечернее занятие перенесли в соседнее здание", "Река поднималась после ливня",
)
EXPECTED_HOMONYMS = {"same_word_different_subject": 28, "ambiguous_shared_term": 24}


def fixed_recent(store, index, current, window, now):
    """Те же границы архива и бюджета, затем только порядок реплик."""
    stamp = current["data"]["sent_at"]
    rows = store.db.execute(
        """SELECT latest FROM ja_messages WHERE scope=? AND retain_until>?
        AND (sent_sort,id)<(?,?) ORDER BY sent_sort DESC,id DESC LIMIT ?""",
        (bytes.fromhex(current["scope"]), now, stamp, current["ident"], window - 1),
    ).fetchall()
    remaining = 4096 - len(current["data"]["message_text"].encode())
    selected = []
    for (version,) in rows:
        source = index.read_source(version, now)
        if not source or source["scope"] != current["scope"]:
            continue
        text = source["data"]["message_text"] or source["transcript"]
        if not text or len(text.encode()) > remaining:
            continue
        selected.append((source, text))
        remaining -= len(text.encode())
    return {source["ident"] for source, _ in selected}, [
        text for _, text in selected
    ] + [current["data"]["message_text"]]


def run():
    from intelligence_context import ContextBuilder
    from journal_memory import JournalMemory
    from qa.search_fixture_250 import message, profile

    now = int(time())
    measurements = defaultdict(list)
    for scenario in SCENARIOS:
        store, index = profile()
        try:
            store.search = SimpleNamespace(index=index)
            store.memory = JournalMemory(store, store.archive, store.archive.fmt_time)
            evidence = dict(scenario.evidence)
            for mid in range(1, 35):
                age = 7200 if (scenario.reply == mid == 2 or scenario.expired_topic and mid == 2) else 30 * (35 - mid)
                text = evidence.get(mid, NOISE[mid % len(NOISE)])
                if scenario.expired_topic and mid == 2:
                    text = scenario.expired_topic
                message(store, mid, text, now=now - age)
            fields = {"reply_to_message": {"message_id": scenario.reply}} if scenario.reply else {}
            message(store, 35, scenario.current, now=now, **fields)
            message(store, 36, scenario.current, now=now + 1)
            current = index.read_source(35, now)
            assert current["data"]["message_id"] == 35
            expected = set(evidence) - {EXPECTED_HOMONYMS.get(scenario.name)}
            builders = {
                f"recent_{size}": lambda size=size: fixed_recent(store, index, current, size, now)
                for size in (3, 5, 10, 20, 30)
            }

            def adaptive():
                selected = ContextBuilder(store).build(35, now)
                assert selected and selected["context"]["messages"][-1]["text"] == scenario.current
                version_ids = {version for version, _ in selected["references"].values()} - {35}
                return version_ids, [v["text"] for v in selected["context"]["messages"]]

            builders["adaptive"] = adaptive
            for name, build in builders.items():
                elapsed = []
                with patch.object(index, "read_source", wraps=index.read_source) as read:
                    for _ in range(6):
                        start = perf_counter()
                        selected, text = build()
                        elapsed.append(perf_counter() - start)
                    reads = read.call_count / len(elapsed)
                # The synthetic fixture inserts one immutable version per message.
                assert max(selected, default=0) < 35
                measurements[name].append(dict(
                    scenario=scenario.name, expected=len(expected), found=len(selected & expected),
                    unrelated=len(selected - expected), complete=expected == selected,
                    context_messages=len(text), text_utf8_bytes=sum(len(v.encode()) for v in text),
                    source_reads=reads, latency_ms=mean(elapsed)*1000,
                ))
        finally:
            store.db.close()
    return {
        name: dict(
            evidence_recall=sum(v["found"] for v in rows) / sum(v["expected"] for v in rows),
            unrelated_messages=sum(v["unrelated"] for v in rows),
            exact_contexts=sum(v["complete"] for v in rows), mean_messages=mean(v["context_messages"] for v in rows),
            mean_text_utf8_bytes=mean(v["text_utf8_bytes"] for v in rows),
            mean_source_reads=mean(v["source_reads"] for v in rows), mean_selection_ms=mean(v["latency_ms"] for v in rows),
            observations=rows,
        )
        for name, rows in measurements.items()
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if os.name == "nt":
        from qa.local_qa_2511 import windows_import_compat
        windows_import_compat()
    stats = run()
    report = dict(
        format=1, platform=platform.platform(), scenarios=len(SCENARIOS),
        source_commit=subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True).strip(),
        working_tree_dirty=bool(subprocess.check_output(["git", "-C", str(ROOT), "status", "--porcelain"])),
        evidence_scope="synthetic pre-model context selection; no generation or runtime admission",
        results=stats,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({name: {k: v for k, v in row.items() if k != "observations"} for name, row in stats.items()}))


if __name__ == "__main__":
    main()
