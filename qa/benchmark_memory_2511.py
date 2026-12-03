"""Детерминированный intent end-to-end: один gold, baseline и candidate раздельно.

Это авторский synthetic audit. Наличие JSON и успех unittest не заменяют качество.
"""
import argparse,hashlib,json,subprocess,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def metrics(rows):
    tp=sum(v['expected'] and v['action'] for v in rows);fp=sum(not v['expected'] and v['action'] for v in rows);fn=sum(v['expected'] and not v['action'] for v in rows);tn=len(rows)-tp-fp-fn
    p=tp/max(1,tp+fp);r=tp/max(1,tp+fn)
    return dict(precision=p,recall=r,f1=2*p*r/max(1e-15,p+r),tp=tp,fp=fp,fn=fn,tn=tn,false_positive_rate=fp/max(1,fp+tn))
def main():
    p=argparse.ArgumentParser();p.add_argument('--source',type=Path,default=ROOT);p.add_argument('--output',type=Path,required=True);a=p.parse_args();sys.path.insert(0,str(a.source.resolve()))
    from journal_nlp import classify
    path=ROOT/'nlp/v4/conversational-v4.jsonl';rows=[json.loads(v) for v in path.read_text(encoding='utf-8').splitlines()];observations=[];latencies=[]
    for row in rows:
        if row['split']=='train':continue
        start=time.perf_counter();value=classify(row['text'],row['role']);latencies.append(time.perf_counter()-start)
        observations.append(dict(id=row['id'],family=row['family'],split=row['split'],category=row['category'],role=row['role'],expected=row['label']=='positive',action=value.decision in ('create','suggest'),reason=value.reason))
    historical=[];frozen=ROOT/'qa/corpus251/nlp-frozen_holdout.jsonl'
    for row in map(json.loads,frozen.read_text(encoding='utf-8').splitlines()):
        message=row['messages'][-1];value=classify(message['text'],message['role'])
        historical.append(dict(id=row['id'],expected=row['expected']['action_expected'],action=value.decision in ('create','suggest')))
    report=dict(format=1,source_commit=subprocess.check_output(['git','-C',str(a.source),'rev-parse','HEAD'],text=True).strip(),working_tree_dirty=bool(subprocess.check_output(['git','-C',str(a.source),'status','--porcelain'],text=True).strip()),runtime_source_sha256={v.name:hashlib.sha256(v.read_bytes()).hexdigest() for v in a.source.glob('*.py')},corpus_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),frozen_251_sha256=hashlib.sha256(frozen.read_bytes()).hexdigest(),historical_frozen_metrics=metrics(historical),validation=metrics([v for v in observations if v['split']=='validation']),test=metrics([v for v in observations if v['split']=='test']),categories={k:metrics([v for v in observations if v['category']==k and v['split']=='test']) for k in sorted({v['category'] for v in observations})},latency_p95_seconds=sorted(latencies)[int((len(latencies)-1)*.95)],observations=observations,independent_human_audit=False,activation='Только отрицательный veto для автоматических instruction/request; явные напоминания и подтверждения защищены.')
    a.output.parent.mkdir(exist_ok=True,parents=True);a.output.write_bytes((json.dumps(report,ensure_ascii=False,indent=2)+'\n').encode());print(json.dumps({k:v for k,v in report.items() if k not in ('observations','categories')}))
if __name__=='__main__':main()
