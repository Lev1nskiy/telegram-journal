"""Замороженный audit V2: известная регрессия после исправлений прагматики.
Веса модели и пороги не обучаются на нём; независимым holdout он уже не считается.
"""
import argparse,hashlib,json,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from journal_nlp import classify
from qa.benchmark_memory_2511 import metrics
def main():
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);a=p.parse_args();path=ROOT/'qa/corpus2511/nlp-frozen-audit-v2.jsonl';observations=[]
    for row in map(json.loads,path.read_text(encoding='utf-8').splitlines()):
        decision=classify(row['text'],row['role']);observations.append(dict(id=row['id'],category=row['category'],role=row['role'],expected=row['expected']['action_expected'],action=decision.decision in ('create','suggest'),decision=decision.decision,reason=decision.reason))
    quality=metrics(observations);passed=quality['precision']>=.95 and quality['recall']>=.9 and quality['false_positive_rate']<=.01
    report=dict(format=2,corpus_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),quality_gate='PASS' if passed else 'NO_GO',metrics=quality,categories={c:metrics([v for v in observations if v['category']==c]) for c in sorted({v['category'] for v in observations})},observations=observations,human_review='NOT_VERIFIED',independent_llm='NOT_VERIFIED',tuned_on_this_audit=True, audit_usage="Known regression after pragmatic fixes; not independent validation")
    a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_bytes((json.dumps(report,indent=2)+'\n').encode());print(json.dumps({k:v for k,v in report.items() if k not in ('observations','categories')}))
if __name__=='__main__':main()
