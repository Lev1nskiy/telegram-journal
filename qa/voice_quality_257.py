"""Voice QA 2.5.7 RC: 200 synthetic OGG fixtures + reference-transcript pipeline.

Scope separation is explicit:
  * 200 synthetic OGG files are hashed and duration-checked locally;
  * reference transcripts (good-quality ASR output) run through the real
    durable Voice job completion -> Memory pipeline for task metrics;
  * real acoustic Groq ASR (WER/CER) is NOT_VERIFIED in this zero-cost/local
    environment because no external provider call is made; espeak-ng is TTS,
    never local ASR.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if sys.platform.startswith("win"):
    from qa.local_qa_2511 import windows_import_compat
    windows_import_compat()

from qa.benchmark_reminders_256 import RuntimeFixture
from reminders_engine import decide, decide_many
from voice_asr import ogg_duration

BASE = int(datetime(2027, 6, 9, 9, 0, tzinfo=timezone.utc).timestamp())
ZONE = "Europe/Moscow"
DEFAULT = ROOT / "qa" / "voice_257"

CHILD = r"""
import json, sys
sys.path.insert(0, ".")
if sys.platform.startswith("win"):
    from qa.local_qa_2511 import windows_import_compat
    windows_import_compat()
from qa.benchmark_reminders_256 import RuntimeFixture
from reminders_engine import decide, decide_many

manifest_path, output_path = sys.argv[1], sys.argv[2]
manifest = json.loads(open(manifest_path, encoding="utf-8").read())
base = 1812522600
zone = "Europe/Moscow"
fixture = RuntimeFixture(now=base)
rows = []
try:
    for row in manifest:
        chat = fixture.new_chat()
        error = None
        tasks = []
        try:
            fixture.send_voice_text(chat, row["reference"], row["role"], mid=1, stamp=base)
            tasks = fixture.tasks(chat)
        except Exception as exc:
            error = type(exc).__name__ + ":" + str(exc)[:120]
        voice_decision = decide(row["reference"], row["role"], base, zone, source_type="voice")
        text_decision = decide(row["reference"], row["role"], base, zone, source_type="text")
        parity = (voice_decision.decision == text_decision.decision
                  and voice_decision.executor == text_decision.executor
                  and voice_decision.temporal.due == text_decision.temporal.due)
        parts = decide_many(row["reference"], row["role"], base, zone, source_type="voice")
        rows.append({
            "id": row["id"], "category": row["category"], "text": row["reference"],
            "role": row["role"], "expected_task": bool(row["expected_task"]),
            "expected_tasks": int(row["expected_tasks"]),
            "actual_tasks": len(tasks),
            "task_statuses": sorted(t.get("status", "") for t in tasks),
            "task_bodies": [t.get("body", "") for t in tasks][:4],
            "source_types": sorted({t.get("source_type", "") for t in tasks}),
            "pipeline_parity": bool(parity),
            "engine_decision": voice_decision.decision,
            "engine_reason": voice_decision.reason_code,
            "engine_parts": len([p for p in parts if p.decision in ("CREATE_TASK", "DEFER_DECISION")]),
            "error": error,
        })
        fixture.reset_tasks()
finally:
    fixture.close()
open(output_path, "w", encoding="utf-8", newline="\n").write(json.dumps(rows, ensure_ascii=False) + "\n")
"""


def ratio(n, d):
    return round(n / d, 6) if d else None


def summarize_rows(rows):
    tp = fp = fn = tn = 0
    errors = []
    parity_ok = sum(row["pipeline_parity"] for row in rows)
    exact_count_ok = 0
    for row in rows:
        if row["error"]:
            errors.append({"id": row["id"], "error": row["error"]})
            if row["expected_task"]:
                fn += 1
            else:
                tn += 1
            continue
        if row["expected_task"]:
            ok = row["actual_tasks"] >= row["expected_tasks"] and row["expected_tasks"] > 0
            exact_count_ok += int(row["actual_tasks"] == row["expected_tasks"])
            if ok:
                tp += 1
            else:
                fn += 1
                errors.append({"id": row["id"], "expected_tasks": row["expected_tasks"],
                               "actual_tasks": row["actual_tasks"], "category": row["category"],
                               "text": row["text"], "reason": row["engine_reason"],
                               "bodies": row["task_bodies"]})
        else:
            if row["actual_tasks"] == 0:
                tn += 1
            else:
                fp += 1
                errors.append({"id": row["id"], "expected_tasks": 0,
                               "actual_tasks": row["actual_tasks"], "category": row["category"],
                               "text": row["text"], "bodies": row["task_bodies"]})
    precision = ratio(tp, tp + fp)
    recall = ratio(tp, tp + fn)
    fpr = ratio(fp, fp + tn)
    categories = {}
    for cat in sorted({row["category"] for row in rows}):
        selected = [row for row in rows if row["category"] == cat]
        ctp = sum(row["expected_task"] and not row["error"]
                  and row["actual_tasks"] >= row["expected_tasks"]
                  and row["expected_tasks"] > 0 for row in selected)
        cfp = sum((not row["expected_task"]) and row["actual_tasks"] > 0 for row in selected)
        cfn = sum(row["expected_task"] and (row["error"] or row["actual_tasks"] < row["expected_tasks"])
                  for row in selected)
        ctn = len(selected) - ctp - cfp - cfn
        categories[cat] = {
            "cases": len(selected), "tp": ctp, "fp": cfp, "fn": cfn, "tn": ctn,
            "precision": ratio(ctp, ctp + cfp), "recall": ratio(ctp, ctp + cfn),
            "false_positive_rate": ratio(cfp, cfp + ctn),
        }
    return {
        "cases": len(rows), "tp": tp, "fp": fp, "fn": fn, "tn": tn,
        "precision": precision, "recall": recall, "false_positive_rate": fpr,
        "task_count_exact": exact_count_ok, "parity_voice_text": parity_ok,
        "parity_total": len(rows), "categories": categories,
        "errors": errors[:30],
    }


def run_baseline(root, manifest_path):
    handler, name = tempfile.mkstemp(prefix="voice257-", suffix=".json")
    os.close(handler)
    try:
        result = subprocess.run(
            [sys.executable, "-c", CHILD, str(manifest_path), name],
            cwd=str(root), capture_output=True, text=True, timeout=600,
        )
        if result.returncode != 0:
            raise RuntimeError(f"Baseline Voice QA failed in {root}: {result.stderr[-1500:]}")
        return json.loads(Path(name).read_text(encoding="utf-8"))
    finally:
        try:
            Path(name).unlink()
        except OSError:
            pass


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=DEFAULT)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--baseline-root", type=Path)
    args = parser.parse_args(argv)
    data_dir = args.data_dir
    manifest_path = data_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest_sha = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
    ogg_files = sorted(data_dir.glob("*.ogg"))
    unique_refs = {" ".join(row["reference"].casefold().replace("ё", "е").split()) for row in manifest}
    audio_errors = []
    durations = []
    for row in manifest:
        path = data_dir / row["file"]
        if not path.is_file():
            audio_errors.append(f"missing:{row['id']}")
            continue
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != row["sha256"]:
            audio_errors.append(f"sha:{row['id']}")
        duration = ogg_duration(raw)
        if duration is None or not 0.1 <= duration <= 30:
            audio_errors.append(f"duration:{row['id']}")
        else:
            durations.append(duration)
    if len(manifest) != 200 or len(ogg_files) != 200 or len(unique_refs) != 200:
        audio_errors.append("manifest_not_200_unique")
    if {p.name for p in ogg_files} != {row["file"] for row in manifest}:
        audio_errors.append("file_set_mismatch")

    fixture = RuntimeFixture(now=BASE)
    rows = []
    try:
        for row in manifest:
            chat = fixture.new_chat()
            error = None
            tasks = []
            try:
                fixture.send_voice_text(chat, row["reference"], row["role"], mid=1, stamp=BASE)
                tasks = fixture.tasks(chat)
            except Exception as exc:
                error = type(exc).__name__ + ":" + str(exc)[:120]
            voice_decision = decide(row["reference"], row["role"], BASE, ZONE, source_type="voice")
            text_decision = decide(row["reference"], row["role"], BASE, ZONE, source_type="text")
            parity = (
                voice_decision.decision == text_decision.decision
                and voice_decision.executor == text_decision.executor
                and voice_decision.temporal.due == text_decision.temporal.due
            )
            parts = decide_many(row["reference"], row["role"], BASE, ZONE, source_type="voice")
            rows.append({
                "id": row["id"], "category": row["category"], "text": row["reference"],
                "role": row["role"], "expected_task": bool(row["expected_task"]),
                "expected_tasks": int(row["expected_tasks"]),
                "actual_tasks": len(tasks),
                "task_statuses": sorted(t.get("status", "") for t in tasks),
                "task_bodies": [t.get("body", "") for t in tasks][:4],
                "source_types": sorted({t.get("source_type", "") for t in tasks}),
                "pipeline_parity": bool(parity),
                "engine_decision": voice_decision.decision,
                "engine_reason": voice_decision.reason_code,
                "engine_parts": len([p for p in parts if p.decision in ("CREATE_TASK", "DEFER_DECISION")]),
                "error": error,
            })
            fixture.reset_tasks()
    finally:
        fixture.close()

    candidate_summary = summarize_rows(rows)
    precision = candidate_summary["precision"]
    recall = candidate_summary["recall"]
    fpr = candidate_summary["false_positive_rate"]
    tp, fp, fn, tn = (candidate_summary[k] for k in ("tp", "fp", "fn", "tn"))
    parity_ok = candidate_summary["parity_voice_text"]
    exact_count_ok = candidate_summary["task_count_exact"]
    errors = candidate_summary["errors"]
    quality_gate = "PASS" if (
        len(manifest) == 200 and not audio_errors
        and precision is not None and precision >= 0.95
        and recall is not None and recall >= 0.90
        and parity_ok == len(rows)
    ) else "NO_GO"
    baseline_summary = None
    delta = None
    if args.baseline_root:
        baseline_rows = run_baseline(args.baseline_root.resolve(), manifest_path.resolve())
        baseline_summary = summarize_rows(baseline_rows)
        delta = {
            key: round((candidate_summary[key] or 0) - (baseline_summary[key] or 0), 6)
            for key in ("precision", "recall", "false_positive_rate")
        }
    report = {
        "format": 1, "version": "2.5.7 RC", "synthetic_only": True,
        "manifest_sha256": manifest_sha,
        "audio_fixtures": {
            "count": len(manifest), "unique_references": len(unique_refs),
            "valid_ogg": len(durations), "errors": audio_errors[:20],
            "duration_seconds": {
                "min": round(min(durations), 3) if durations else None,
                "median": round(statistics.median(durations), 3) if durations else None,
                "max": round(max(durations), 3) if durations else None,
                "mean": round(statistics.mean(durations), 3) if durations else None,
            },
            "origin": "synthetic Russian espeak-ng TTS + ffmpeg Opus; no real recordings",
        },
        "reference_transcript_pipeline": candidate_summary,
        "baseline_reference_transcript_pipeline": baseline_summary,
        "delta_vs_baseline": delta,
        "thresholds": {"cases_gte": 200, "precision_gte": 0.95, "recall_gte": 0.90},
        "quality_gate": quality_gate,
        "acoustic_asr": {
            "external_groq_live_qa": "NOT_VERIFIED",
            "wer": "NOT_VERIFIED", "cer": "NOT_VERIFIED",
            "reason": "No external Groq request was made in this local zero-cost environment; "
                      "provider consent/key and owner-run voice_real_qa remain required. "
                      "espeak-ng is synthetic TTS, not local ASR.",
            "mock_tests": "existing voice quality/mock suites cover provider mocks; not a substitute for live ASR",
        },
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8", newline="\n")
    print(json.dumps({
        "quality_gate": quality_gate, "fixtures": len(manifest),
        "audio_errors": audio_errors[:5],
        "precision": precision, "recall": recall, "fpr": fpr,
        "tp": tp, "fp": fp, "fn": fn, "tn": tn,
        "task_count_exact": exact_count_ok, "parity": f"{parity_ok}/{len(rows)}",
        "errors": [e for e in errors[:8]],
    }, ensure_ascii=False))
    return 0 if quality_gate == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
