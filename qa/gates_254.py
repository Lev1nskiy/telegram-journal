"""Используем существующие критерии Memory для новых отчётов без переноса старых результатов."""
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ops.verify_local_release import quality_gates

def assess(folder,commit):
    computed = quality_gates(folder,commit,next_release=True)
    names = ("memory_compatibility","memory_acceptance","memory_narration","memory_v5",
             "nlp_quality","cross_message_quality")
    result = {name:computed[name] for name in names}
    for report in ("memory-candidate","memory-acceptance","memory-v5","nlp-quality",
                   "memory-narration-audit","memory-narration-development","context-252"):
        raw=json.loads((folder/(report+".json")).read_bytes())
        print(report,raw.get("historical_frozen_metrics") or raw.get("metrics") or raw.get("cross_message_resolution"))
    print(json.dumps(result,ensure_ascii=False))
    return result

if __name__=="__main__":
    folder=Path(sys.argv[1])
    gates=assess(folder,sys.argv[2])
    (folder/"gates.json").write_text(json.dumps(gates,indent=2))
    sys.exit(any(gate!="PASS" for gate in gates.values()))
