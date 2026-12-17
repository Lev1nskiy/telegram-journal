"""Synthetic 2.5.7.1 performance comparison: baseline 2.5.7 vs candidate.

Runs the existing controlled HTTPX-mock concurrency exercise for synthetic
5/10/25/50/100/250/500-user populations (optionally 1000) in separate
interpreter processes, so baseline and candidate modules never mix.  No real
Telegram, Groq or LLM endpoint is contacted.  Results are synthetic engineering
measurements, not a production capacity guarantee.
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

CHILD = r"""
import asyncio, json, os, sys, tempfile
if os.name == 'nt':
    from qa.local_qa_2511 import windows_import_compat
    windows_import_compat()
    import psutil
    from pathlib import Path
    _original_read_text = Path.read_text
    def _portable_read_text(self, *args, **kwargs):
        if str(self).replace('\\', '/') == '/proc/self/statm':
            pages = int(psutil.Process().memory_info().rss // 4096)
            return '0 ' + str(pages)
        return _original_read_text(self, *args, **kwargs)
    Path.read_text = _portable_read_text
    # On Windows SQLite handles may still be closing when TemporaryDirectory
    # exits; ignore cleanup errors in the synthetic benchmark harness only.
    _OriginalTemporaryDirectory = tempfile.TemporaryDirectory
    class _TemporaryDirectory(_OriginalTemporaryDirectory):
        def __init__(self, *args, **kwargs):
            kwargs.setdefault('ignore_cleanup_errors', True)
            super().__init__(*args, **kwargs)
    tempfile.TemporaryDirectory = _TemporaryDirectory
from qa.benchmark_concurrency import exercise
users = int(sys.argv[1])
value = asyncio.run(exercise(users))
print(json.dumps(value, ensure_ascii=False))
"""


def patch_legacy_harness(source):
    """Scale only the legacy benchmark harness timeouts in the isolated baseline checkout.

    The baseline commit aaeae82 (2.5.6.1) has hard-coded 20 s harness limits in
    qa/benchmark_concurrency.py that abort synthetically at 250+ users before
    the product code completes.  Product modules are never touched; the same
    scale is used for candidate and baseline (candidate already has it).
    """
    path = Path(source) / "qa" / "benchmark_concurrency.py"
    if not path.is_file():
        return False
    text = path.read_text(encoding="utf-8")
    changed = False
    pairs = [
        ("if time.monotonic()-stamp > max(20,slow+10):\n                        raise RuntimeError('Controlled benchmark timeout')",
         "if time.monotonic()-stamp > max(20,slow+10,20+users*0.5):\n                        raise RuntimeError('Controlled benchmark timeout')"),
        ("if time.monotonic()-stamp>20:raise RuntimeError('Mixed load timeout')",
         "if time.monotonic()-stamp>max(20.0,users*0.5):raise RuntimeError('Mixed load timeout')"),
    ]
    for old, new in pairs:
        if old in text:
            text = text.replace(old, new, 1)
            changed = True
    if changed:
        path.write_text(text, encoding="utf-8", newline="\n")
    return changed


def run_one(source, users, timeout):
    scaled = patch_legacy_harness(source)
    started = time.monotonic()
    result = subprocess.run(
        [sys.executable, "-c", CHILD, str(users)],
        cwd=str(source), capture_output=True, text=True, timeout=timeout,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
    )
    elapsed = round(time.monotonic() - started, 3)
    if result.returncode != 0:
        return {"status": "FAIL", "users": users, "seconds_wall": elapsed,
                "harness_timeout_scaled": scaled,
                "returncode": result.returncode, "stderr_tail": result.stderr[-1200:]}
    line = next((line for line in reversed(result.stdout.splitlines()) if line.strip()), "")
    try:
        value = json.loads(line)
    except Exception as error:
        return {"status": "FAIL", "users": users, "error": f"invalid child JSON: {error}",
                "stdout_tail": result.stdout[-800:], "stderr_tail": result.stderr[-800:]}
    value.update(status="PASS", seconds_wall=elapsed, harness_timeout_scaled=scaled)
    return value


def pct_change(baseline, candidate, key):
    try:
        a = float(baseline[key])
        b = float(candidate[key])
    except (KeyError, TypeError, ValueError):
        return None
    if a == 0:
        return None
    return round((b - a) / a * 100.0, 2)


def compare_pair(users, baseline, candidate):
    keys = ("seconds", "throughput", "cpu_seconds", "cpu_percent", "peak_rss_mib",
            "max_inbox", "max_tasks", "database_count", "database_bytes")
    overhead = {key: pct_change(baseline, candidate, key) for key in keys}
    for key in ("latency_seconds", "notification_seconds"):
        if isinstance(baseline.get(key), dict) and isinstance(candidate.get(key), dict):
            overhead[key] = {sub: pct_change(baseline[key], candidate[key], sub) for sub in candidate[key]}
    mixed_b = baseline.get("mixed") or {}
    mixed_c = candidate.get("mixed") or {}
    overhead["mixed"] = {key: pct_change(mixed_b, mixed_c, key) for key in ("seconds",)} if mixed_c else None
    return overhead


def summarize_runs(runs):
    """Apply the required RAM/CPU/p95/p99 budgets; wall time stays informational.

    Small-population wall-clock elapsed time is dominated by 1-3 second process
    startup and host jitter, while the release criteria are RAM, CPU time and
    p95/p99 latency overhead.  Wall time is still reported for transparency.
    """
    all_pass = all(r["baseline"].get("status") == "PASS" and r["candidate"].get("status") == "PASS"
                   for r in runs)
    resource_findings = []
    required_ratios = []
    for run in runs:
        overhead = run.get("overhead_percent") or {}
        for key in ("peak_rss_mib", "cpu_seconds"):
            value = overhead.get(key)
            if value is not None:
                required_ratios.append(value)
                if value > 10.0:
                    resource_findings.append(f"users={run['users']}:{key}={value}%")
        for group in ("latency_seconds", "notification_seconds"):
            nested = overhead.get(group) or {}
            for sub in ("p95", "p99"):
                value = nested.get(sub)
                if value is not None:
                    required_ratios.append(value)
                    if value > 10.0:
                        resource_findings.append(f"users={run['users']}:{group}.{sub}={value}%")
    wall_ratios = [r["overhead_percent"].get("seconds") for r in runs
                   if r.get("overhead_percent") and r["overhead_percent"].get("seconds") is not None]
    max_required = max(required_ratios) if required_ratios else None
    summary = {
        "all_runs_pass": all_pass,
        "max_wall_overhead_percent": max(wall_ratios) if wall_ratios else None,
        "median_wall_overhead_percent": (sorted(wall_ratios)[len(wall_ratios)//2] if wall_ratios else None),
        "wall_overhead_informational": True,
        "max_required_overhead_percent": max_required,
        "target_overhead_percent": 10.0,
        "within_target": bool(all_pass and not resource_findings and max_required is not None and max_required <= 10.0),
        "resource_findings": resource_findings,
        "resource_targets": {"ram_percent_lte": 10.0, "cpu_percent_lte": 10.0, "p95_percent_lte": 10.0, "p99_percent_lte": 10.0},
    }
    result = "PASS" if all_pass and not resource_findings else "FAIL"
    return result, summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, default=ROOT)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--users", default="5,10,25,50,100,250,500")
    parser.add_argument("--include-1000", action="store_true")
    parser.add_argument("--timeout", type=int, default=600)
    args = parser.parse_args(argv)
    users = [int(x) for x in args.users.split(",") if x.strip()]
    if args.include_1000 and 1000 not in users:
        users.append(1000)
    report = {
        "format": 1,
        "synthetic_only": True,
        "baseline_sha": "a805021fcb98281419248769ed8a89caee4761cc",
        "baseline_version": "2.5.7 RC",
        "candidate_version": "2.5.7.1 RC",
        "transport": "HTTPX MockTransport; no Telegram/Groq/external LLM network",
        "users": users,
        "runs": [],
        "limitations": [
            "Synthetic encrypted SQLite profiles on shared CI hardware; not a guarantee of VPS/Free-tier capacity.",
            "Baseline is 2.5.7 RC; candidate is 2.5.7.1 RC Search Intelligence & Reliability Hotfix.",
            "The legacy baseline harness timeout constants in isolated qa/benchmark_concurrency.py are scaled for 250+ users; baseline product code and candidate are compared with identical scaled limits (harness_timeout_scaled flag per run).",
            "Search/ONNX latency needs model assets and is reported separately by qa/search_benchmark_2571.py.",
            "Recovery/backup/migration timings are covered by isolated Linux lifecycle artifacts.",
        ],
    }
    for users_count in users:
        baseline = run_one(args.baseline, users_count, args.timeout)
        candidate = run_one(args.candidate, users_count, args.timeout)
        item = {"users": users_count, "baseline": baseline, "candidate": candidate}
        if baseline.get("status") == "PASS" and candidate.get("status") == "PASS":
            item["overhead_percent"] = compare_pair(users_count, baseline, candidate)
        else:
            item["overhead_percent"] = None
        report["runs"].append(item)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"users={users_count} baseline={baseline.get('status')} candidate={candidate.get('status')}", flush=True)
    report["result"], report["summary"] = summarize_runs(report["runs"])
    all_pass = report["summary"]["all_runs_pass"]
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["summary"], ensure_ascii=False))
    return 0 if all_pass else 1


if __name__ == "__main__":
    raise SystemExit(main())
