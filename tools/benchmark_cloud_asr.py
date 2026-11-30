"""Opt-in real Groq comparison on checked-in synthetic audio only. No private inputs."""

import argparse, asyncio, hashlib, json, os, sys, time
from pathlib import Path
from dataclasses import replace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from voice_asr import (
    VoiceConfig,
    GroqASRProvider,
    FreeTierQuotaManager,
    ASRError,
    transcript_quality,
)
from journal_nlp import classify, morphology, normalize, temporal
from memory_multitask import clauses

ROOT = Path(__file__).resolve().parents[1]


def distance(a, b):
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        new = [i]
        for j, y in enumerate(b, 1):
            new.append(min(new[-1] + 1, row[j] + 1, row[j - 1] + (x != y)))
        row = new
    return row[-1]


async def main():
    p = argparse.ArgumentParser()
    p.add_argument("--allow-synthetic-upload", action="store_true")
    p.add_argument(
        "--models",
        nargs="+",
        choices=["whisper-large-v3-turbo", "whisper-large-v3"],
        default=["whisper-large-v3-turbo"],
    )
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    c = VoiceConfig.environment()
    reason = c.unavailable(os.environ.get("GROQ_API_KEY", ""))
    if reason or not a.allow_synthetic_upload:
        raise SystemExit(
            "NOT RUN: " + (reason or "explicit synthetic upload flag required")
        )
    manifest = json.loads((ROOT / "nlp/voice/manifest.json").read_text())
    quota = FreeTierQuotaManager(a.output.with_suffix(".quota.sqlite3"), c)
    rows = []
    try:
        for model in a.models:
            provider = GroqASRProvider(
                os.environ["GROQ_API_KEY"], replace(c, model=model)
            )
            try:
                for case in manifest:
                    raw = (ROOT / "nlp/voice" / case["file"]).read_bytes()
                    if hashlib.sha256(raw).hexdigest() != case["sha256"]:
                        raise SystemExit("Synthetic fixture checksum mismatch")
                    while True:
                        ok, due = quota.reserve(case["duration"])
                        if ok:
                            break
                        if due - time.time() > 3600:
                            raise SystemExit("Quota exhausted; no fallback")
                        await asyncio.sleep(min(60, max(1, due - time.time())))
                    start = time.monotonic()
                    try:
                        response = await provider.transcribe(raw)
                    except ASRError as e:
                        rows.append({"id": case["id"], "model": model, "error": e.code})
                        if e.code in ("QUOTA", "CREDENTIALS"):
                            break
                        continue
                    text, quality = transcript_quality(response, case["duration"])
                    actual = response.get("text", "")
                    reference = case["reference"].casefold()
                    normalized = actual.casefold()
                    import re

                    refwords = re.findall(r"\w+", reference)
                    words = re.findall(r"\w+", normalized)
                    decision = (
                        classify(text, case["role"], mode="strict").decision
                        if text
                        else "ignore"
                    )
                    expected_actions=case.get("expected_action_lemmas",[])
                    candidates=[]
                    if text:
                        for clause in clauses(text):
                            d=classify(clause,case['role'],mode='strict')
                            if d.decision in ('create','suggest'):
                                lemmas={p[0][0] for w in __import__('re').findall('[а-я]+',normalize(clause)) if (p:=morphology(w))}
                                candidates.append((d,lemmas,clause))
                    used=set();matched=assignees=0
                    for expected in expected_actions:
                        for i,(d,lemmas,clause) in enumerate(candidates):
                            if i not in used and set(expected)<=lemmas:
                                used.add(i);matched+=1
                                assignees+=d.assignee==case.get('expected_assignee','owner')
                                break
                    rows.append(
                        {
                            "id": case["id"],
                            "model": model,
                            "task_tp":matched,"task_fp":len(candidates)-matched,"task_fn":len(expected_actions)-matched,
                            "assignee_correct":assignees,"assignee_evaluated":matched,
                            "temporal_consistency_with_reference_parser": [temporal(v,1796032800).due for v in clauses(actual)]==[temporal(v,1796032800).due for v in clauses(case['reference'])],
                            "wer": distance(refwords, words) / max(1, len(refwords)),
                            "cer": distance(reference, normalized)
                            / max(1, len(reference)),
                            "quality": quality,
                            "decision": decision,
                            "expected": case["expected_decision"],
                            "latency_seconds": time.monotonic() - start,
                        }
                    )
            finally:
                await provider.close()
    finally:
        quota.close()
    aggregate={}
    for model in a.models:
        items=[r for r in rows if r['model']==model and 'task_tp' in r]
        tp=sum(r['task_tp'] for r in items);fp=sum(r['task_fp'] for r in items);fn=sum(r['task_fn'] for r in items)
        precision=tp/max(1,tp+fp);recall=tp/max(1,tp+fn)
        aggregate[model]={'task_precision':precision,'task_recall':recall,'task_f1':2*precision*recall/max(1e-12,precision+recall),
            'assignee_accuracy':sum(r['assignee_correct'] for r in items)/max(1,sum(r['assignee_evaluated'] for r in items)),
            'temporal_consistency':sum(r['temporal_consistency_with_reference_parser'] for r in items)/max(1,len(items)),
            'wer_mean':sum(r['wer'] for r in items)/max(1,len(items)), 'cer_mean':sum(r['cer'] for r in items)/max(1,len(items)),
            'samples':len(items),'errors':sum('error' in r for r in rows if r['model']==model)}
    a.output.write_text(
        json.dumps(
            {"actual_cloud": True, "synthetic_only": True, "records": rows,"aggregate":aggregate,"temporal_metric_note":"consistency with the reference parser, not independent temporal ground truth"},
            ensure_ascii=False,
            indent=2,
        )
        + "\n"
    )


if __name__ == "__main__":
    asyncio.run(main())
