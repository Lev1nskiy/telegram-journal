"""Paired 2.4.3/2.4.4 runtimes + isolated NLP timings. No real Telegram API."""

import argparse
import json
import subprocess
import sys
import time
import resource
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from qa.benchmark_concurrency import percentiles


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--baseline-dir", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--soak", type=int, default=60)
    a = p.parse_args()
    root = Path(__file__).resolve().parents[1]
    report = {
        "python": sys.version,
        "baseline_sha": "3b3fbfc8526f7f2d15d574152f579e3596338372",
        "transport": "HTTPX MockTransport; no live Telegram",
        "runs": [],
    }
    code = "import asyncio,json;from qa.benchmark_concurrency import exercise;print(json.dumps(asyncio.run(exercise({users},duration={duration},slow={slow},native=True))))"

    def run(source, users, duration=0, slow=0):
        raw = subprocess.check_output(
            [
                sys.executable,
                "-c",
                code.format(users=users, duration=duration, slow=slow),
            ],
            cwd=source,
            text=True,
        )
        return json.loads(raw)

    def save():
        a.output.write_text(json.dumps(report, indent=2) + "\n")

    for users in (2, 5, 10, 25, 50, 100):
        before = run(a.baseline_dir, users)
        after = run(root, users)
        report["runs"].append(
            {"users": users, "baseline_243": before, "candidate_244": after}
        )
        save()
        print(
            f"{users} users: version p95 {before['latency_seconds']['p95']:.4f} -> {after['latency_seconds']['p95']:.4f}",
            flush=True,
        )
    report["slow_45"] = run(root, 2, slow=45)
    save()
    print("45s slow response completed", flush=True)
    report["soak"] = run(root, 10, duration=a.soak)
    save()
    print("Soak complete", flush=True)
    from journal_nlp import classify, temporal, morphology

    texts = [
        "Скинь пж отчёт завтра в 18:00",
        "Я завтра подготовлю презентацию",
        "Не покупай молоко",
        "Сможешь забрать документы после пар?",
        "Пожалуйста, перепаяй разъём",
        "По поводу обсуждения: напомни мне оплатить интернет",
    ]
    phases = {
        "morphology": lambda i: morphology("отформатируй"),
        "classification": lambda i: classify(
            texts[i % len(texts)], "peer" if i % 2 else "owner"
        ),
        "temporal": lambda i: temporal(texts[i % len(texts)], 1796032800),
    }
    cpu = time.process_time()
    cold = time.perf_counter()
    classify("Купи молоко", "peer")
    report["nlp_cold_seconds"] = time.perf_counter() - cold
    report["nlp"] = {}
    for name, fn in phases.items():
        values = []
        for i in range(600):
            start = time.perf_counter()
            fn(i)
            values.append(time.perf_counter() - start)
        report["nlp"][name] = {**percentiles(values), "samples": len(values)}
    report["nlp_cpu_seconds"] = time.process_time() - cpu
    report["nlp_process_peak_rss_mib"] = (
        resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    )
    save()


if __name__ == "__main__":
    main()
