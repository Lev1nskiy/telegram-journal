"""Frozen synthetic corpus comparison in separate authentic-version processes."""

import argparse, json, subprocess, sys, time, resource
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--baseline-dir", type=Path)
    p.add_argument("--source", type=Path)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    if a.source:
        sys.path.insert(0, str(a.source))
        from journal_nlp import classify

        rows = [
            json.loads(l)
            for l in (ROOT / "nlp/v2/dataset-v2.jsonl").read_text().splitlines()
        ]
        out = {}
        lat = []
        for split in ("validation", "test"):
            data = [r for r in rows if r["split"] == split]
            values = []
            for r in data:
                start = time.perf_counter()
                d = classify(r["text"], r["role"])
                lat.append(time.perf_counter() - start)
                values.append(d)
            counts = {
                k: 0
                for k in (
                    "tp",
                    "fp",
                    "fn",
                    "tn",
                    "valid_suggestions",
                    "invalid_suggestions",
                    "correct_assignee",
                    "indirect_found",
                    "indirect_total",
                )
            }
            for r, d in zip(data, values):
                g = r["label"] == "positive"
                auto = d.decision == "create"
                counts[
                    "tp" if g and auto else "fp" if auto else "fn" if g else "tn"
                ] += 1
                if d.decision == "suggest":
                    counts[
                        "valid_suggestions"
                        if r["label"] != "negative"
                        else "invalid_suggestions"
                    ] += 1
                if g and d.assignee == "owner":
                    counts["correct_assignee"] += 1
                if g and r["family"] in ("polite", "ability"):
                    counts["indirect_total"] += 1
                    counts["indirect_found"] += auto
            p = counts["tp"] / max(1, counts["tp"] + counts["fp"])
            rec = counts["tp"] / max(1, counts["tp"] + counts["fn"])
            out[split] = {
                **counts,
                "auto_precision": p,
                "auto_recall": rec,
                "auto_f1": 2 * p * rec / max(1e-12, p + rec),
                "suggestion_precision": counts["valid_suggestions"]
                / max(1, counts["valid_suggestions"] + counts["invalid_suggestions"]),
                "assignee_accuracy_positive": counts["correct_assignee"]
                / max(1, sum(r["label"] == "positive" for r in data)),
                "indirect_recall": counts["indirect_found"]
                / max(1, counts["indirect_total"]),
            }
        lat.sort()
        out["latency_seconds"] = {
            f"p{q}": lat[int((len(lat) - 1) * q / 100)] for q in (50, 95, 99)
        }
        out["cpu_seconds"] = time.process_time()
        out["peak_rss_mib"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
        import hashlib, journal_nlp

        out["nlp_sha256"] = hashlib.sha256(
            Path(journal_nlp.__file__).read_bytes()
        ).hexdigest()
        gate = Path(journal_nlp.__file__).with_name("memory_eligibility.py")
        out["gate_sha256"] = (
            hashlib.sha256(gate.read_bytes()).hexdigest() if gate.exists() else None
        )
        out["synthetic_only"] = True
        a.output.write_text(json.dumps(out, indent=2) + "\n")
        return
    if not a.baseline_dir:
        raise SystemExit("--baseline-dir required")
    reports = {}
    for name, src in (("2.4.5", a.baseline_dir), ("2.4.5.1", ROOT)):
        dest = a.output.with_name("comparison-" + name + ".json")
        subprocess.run(
            [sys.executable, __file__, "--source", str(src), "--output", str(dest)],
            check=True,
        )
        reports[name] = json.loads(dest.read_text())
    reports["caveat"] = (
        "Shared factored development corpus; no private messages, no independent live quality claim. STRICT suggestion delivery is tested in runtime stress separately."
    )
    a.output.write_text(json.dumps(reports, indent=2) + "\n")
    print(json.dumps(reports, indent=2))


if __name__ == "__main__":
    main()
