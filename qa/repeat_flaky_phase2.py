"""Repeat the historically flaky concurrency/delivery tests (default 30x).

Each iteration runs in a fresh interpreter and includes the Phase II
event-driven ingress wait synchronization.  Linux CI uses this script to prove
stability of the two previously timed-out scenarios.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]

CODE = r"""
import json
import sys
sys.path.insert(0, '.')
if sys.platform.startswith('win'):
    from qa.local_qa_2511 import windows_import_compat
    windows_import_compat()
import unittest
suite = unittest.defaultTestLoader.loadTestsFromNames([
    'qa.test_concurrency', 'qa.test_delivery_251'
])
result = unittest.TextTestRunner(verbosity=0).run(suite)
print(json.dumps({'tests_run': result.testsRun, 'failures': len(result.failures),
                  'errors': len(result.errors), 'skipped': len(result.skipped),
                  'ok': result.wasSuccessful()}))
sys.exit(0 if result.wasSuccessful() else 1)
"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iterations", type=int, default=30)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--timeout", type=int, default=180)
    args = parser.parse_args(argv)
    report = {"format": 1, "iterations": args.iterations, "platform": sys.platform,
              "modules": ["qa.test_concurrency", "qa.test_delivery_251"],
              "results": [], "result": "PASS"}
    for iteration in range(1, args.iterations + 1):
        started = time.monotonic()
        try:
            run = subprocess.run(
                [sys.executable, "-c", CODE], cwd=str(ROOT), capture_output=True,
                text=True, timeout=args.timeout,
                env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
            )
            elapsed = round(time.monotonic() - started, 3)
            line = next((line for line in reversed(run.stdout.splitlines()) if line.strip()), "")
            try:
                values = json.loads(line)
            except Exception:
                values = {"ok": False, "parse_error": True, "stdout_tail": run.stdout[-800:],
                          "stderr_tail": run.stderr[-800:]}
            values.update(iteration=iteration, exit_code=run.returncode, seconds=elapsed)
            if run.returncode != 0:
                values["ok"] = False
                values["stderr_tail"] = run.stderr[-1200:]
                report["result"] = "FAIL"
        except subprocess.TimeoutExpired as error:
            values = {"iteration": iteration, "ok": False, "exit_code": None,
                      "seconds": round(time.monotonic() - started, 3),
                      "error": "TIMEOUT", "stderr_tail": (error.stderr or "")[-800:] if isinstance(error.stderr, str) else ""}
            report["result"] = "FAIL"
        report["results"].append(values)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"iteration={iteration}/{args.iterations} ok={values.get('ok')} seconds={values.get('seconds')}", flush=True)
    passed = sum(1 for item in report["results"] if item.get("ok") is True)
    report["passed_iterations"] = passed
    report["failed_iterations"] = args.iterations - passed
    report["max_seconds"] = max((item.get("seconds", 0) for item in report["results"]), default=0)
    report["result"] = "PASS" if passed == args.iterations else "FAIL"
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("result", "iterations", "passed_iterations", "failed_iterations", "max_seconds")}, ensure_ascii=False))
    return 0 if report["result"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
