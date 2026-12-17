"""Repeat critical 2.5.7.1 search/gate flows 50+ times; fail on any flake."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if os.name == "nt":
    from qa.local_qa_2511 import windows_import_compat
    windows_import_compat()

from search_relevance_gate import assess, query_profile, candidate_profile  # noqa: E402
from search_contracts import parse_query  # noqa: E402
from search_providers import matches  # noqa: E402


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iterations", type=int, default=50)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.iterations < 1:
        raise SystemExit("iterations must be positive")
    outcome = []
    started = time.monotonic()
    for index in range(args.iterations):
        try:
            # 1) Repeated gate decisions are deterministic and fail closed.
            q = query_profile("Когда приём у стоматолога в клинике «МедСервис» во вторник?")
            accepted_ok, decision_ok, score_ok = assess(
                q, "Талон T-6920: приём у стоматолога в клинике «МедСервис» во вторник.", 0.91)
            accepted_bad, decision_bad, _ = assess(
                q, "Талон T-6920: приём у стоматолога в клинике «МедСервис» в пятницу.", 0.99)
            accepted_pol, decision_pol, _ = assess(
                query_profile("Я не оплачивал услугу «интернет» для «Вектор»?"),
                "Оплата услуги «интернет» для «Вектор» прошла в среду.", 0.99)
            if not (accepted_ok and decision_ok == "RELEVANT"
                    and not accepted_bad and decision_bad == "NOT_RELEVANT_DATE_CONFLICT"
                    and not accepted_pol and decision_pol == "NOT_RELEVANT_POLARITY"):
                raise AssertionError("gate decision instability")
            # 2) Repeated profile parsing remains bounded and non-throwing.
            parsed = parse_query(11, "  --exact   когда приём  ", now=1800000000 + index)
            if parsed.search_mode != "exact" or parsed.query != "когда приём":
                raise AssertionError("parser instability")
            # 3) Cross-scope access filter remains fail-closed every iteration.
            fake = {"chat": 22, "version": 1, "latest": 1, "availability": "stored",
                    "owner": 11, "text": "x", "data": {"sent_at": 10, "sender_id": 22,
                                                        "media_type": "text"}}
            query = parse_query(11, "x", now=1800000000, filters={"chat": 99})
            if matches(fake, query):
                raise AssertionError("scope filter instability")
            outcome.append({"iteration": index + 1, "result": "PASS"})
        except Exception as error:  # pragma: no cover - failure path
            outcome.append({"iteration": index + 1, "result": "FAIL",
                            "error": type(error).__name__ + ":" + str(error)[:160]})
    passed = sum(item["result"] == "PASS" for item in outcome)
    report = {
        "format": 1, "version": "2.5.7.1 RC", "synthetic_only": True,
        "iterations": args.iterations, "passed_iterations": passed,
        "result": "PASS" if passed == args.iterations else "FAIL",
        "seconds": round(time.monotonic() - started, 3),
        "outcomes": outcome,
        "limitations": ["Повторяет критические детерминированные 2.5.7.1 flows; полный concurrency flaky suite выполняется отдельно 50 итерациями."],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"result": report["result"], "passed_iterations": passed,
                      "iterations": args.iterations, "seconds": report["seconds"]}, ensure_ascii=False))
    return 0 if report["result"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
