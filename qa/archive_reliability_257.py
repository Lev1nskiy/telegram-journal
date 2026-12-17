"""Dedicated Archive Reliability QA gate for Telegram Journal 2.5.7 RC.

Runs synthetic archive/PR27/ingress suites in-process and emits a JSON report
with real unittest counts.  No network, real Telegram accounts, user data or
secrets are used.  The full regression job also includes these modules; this
script provides an explicit artifact for the Archive QA release gate.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if os.name == "nt":
    from qa.local_qa_2511 import windows_import_compat
    windows_import_compat()

MODULES = (
    "qa.test_dialog_archive",
    "qa.test_native_access",
    "qa.test_ingress_2502",
    "qa.test_ephemeral_media",
    "qa.test_reply_media_probe",
)


def run_module(name):
    started = time.monotonic()
    suite = unittest.defaultTestLoader.loadTestsFromName(name)
    result = unittest.TextTestRunner(verbosity=0).run(suite)
    errors = []
    for test, trace in result.failures + result.errors:
        errors.append({"test": test.id(), "error": trace.splitlines()[-1][:240]})
    return {
        "module": name,
        "tests_run": result.testsRun,
        "passed": result.testsRun - len(result.failures) - len(result.errors)
                  - len(result.skipped),
        "failures": len(result.failures),
        "errors": len(result.errors),
        "skipped": len(result.skipped),
        "ok": result.wasSuccessful() and not result.skipped,
        "seconds": round(time.monotonic() - started, 3),
        "error_samples": errors[:10],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    modules = [run_module(name) for name in MODULES]
    total = sum(item["tests_run"] for item in modules)
    passed = sum(item["passed"] for item in modules)
    failed = sum(item["failures"] + item["errors"] + item["skipped"] for item in modules)
    ok = all(item["ok"] for item in modules) and total > 0 and failed == 0
    report = {
        "format": 1,
        "version": "2.5.7 RC",
        "synthetic_only": True,
        "scope": "Archive Reliability + PR27 integration + ingress recovery",
        "modules": modules,
        "tests_run": total,
        "passed": passed,
        "failed": failed,
        "result": "PASS" if ok else "FAIL",
        "requirements": {
            "unexplained_internal_losses": 0,
            "duplicate_archive_records": 0,
            "duplicate_notifications": 0,
            "cross_account_leaks": 0,
            "unexplained_losses_after_restart": 0,
        },
        "limitations": [
            "Синтетические сценарии с локальными fake-транспортами; внешние лимиты Telegram API проверяются отдельно и не выдаются за доставленные события.",
            "Полный Linux lifecycle и production Live QA фиксируются отдельными артефактами/статусами.",
        ],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8", newline="\n")
    print(json.dumps({"result": report["result"], "tests_run": total,
                      "passed": passed, "failed": failed,
                      "modules": {item["module"]: item["ok"] for item in modules}},
                     ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
