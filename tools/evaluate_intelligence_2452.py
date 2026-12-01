"""Frozen V3 classifier and encrypted handler/outbox evaluation, synthetic only."""
import argparse,hashlib,json,math,resource,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
p=argparse.ArgumentParser();p.add_argument('--source',type=Path,required=True);p.add_argument('--splits',default='test,holdout');p.add_argument('--output',type=Path,required=True);a=p.parse_args()
sys.path.insert(0,str(a.source))
from qa.test_intelligent_memory import MemoryTest
from journal_nlp import classify
from journal_classifier import IntentModel
model_path=a.source/'nlp/v3/actionability-v3.json.gz'
if model_path.exists():
 import gzip
 model=IntentModel(json.loads(gzip.decompress(model_path.read_bytes())))
 threshold=json.loads(model_path.with_name('actionability-v3-threshold.json').read_text())['threshold']
else:model=None
rows=[]
for name in ('dataset-v3.jsonl','holdout-v3.jsonl'):
 rows += [json.loads(v) for v in (ROOT/'nlp/v3'/name).read_text().splitlines()]
rows=[r for r in rows if r['split'] in a.splits.split(',')]
def counts():return dict(tp=0,fp=0,fn=0,tn=0)
def metrics(c):
 p=c['tp']/max(1,c['tp']+c['fp']);r=c['tp']/max(1,c['tp']+c['fn'])
 return dict(c,precision=p,recall=r,f1=2*p*r/max(1e-12,p+r),false_positive_rate=c['fp']/max(1,c['fp']+c['tn']),false_negative_rate=c['fn']/max(1,c['fn']+c['tp']))
def add(c,g,pred):c['tp' if g and pred else 'fp' if pred else 'fn' if g else 'tn']+=1
out={'synthetic_only':True,'source':str(a.source),'splits':a.splits,'rows':len(rows),'classifier':counts(),'model_actionability':counts() if model else None,'pipeline':dict(tp=0,fp=0,fn=0,tn=0),'negative_rows':0,'false_notifications':0,'valid_suggestions':0,'invalid_suggestions':0,'assignee_correct':0,'assignee_evaluated':0,'by_intent':{},'failures':[]}
lat=[];cpu=time.process_time();started=time.perf_counter()
for row in rows:
 g=row['label']=='positive';t=time.perf_counter();d=classify(row['text'],row['role']);lat.append(time.perf_counter()-t)
 add(out['classifier'],g,d.decision=='create')
 if model and not row['context_dependency']:
  label,score=model.predict(row['text'],row['role']);prob=score if label=='positive' else 1-score;add(out['model_actionability'],g,prob>=threshold)
 f=MemoryTest('test_undated_request_owner_commitment_and_peer_delegation');f.setUp()
 try:
  f.clear()
  for mid,msg in enumerate(row['messages'] or [dict(text=row['text'],role=row['role'])],1):
   f.send(msg['text'],sender=11 if msg['role']=='owner' else 22,mid=mid)
  tasks=f.tasks();auto=[t for t in tasks if t['status']!='NEEDS_CONFIRMATION'];suggest=[t for t in tasks if t['status']=='NEEDS_CONFIRMATION'];expected=row['expected_count']
  c=out['pipeline'];c['tp']+=min(len(auto),expected);c['fp']+=max(0,len(auto)-expected);c['fn']+=max(0,expected-len(auto));c['tn']+=not g and not auto
  by=out['by_intent'].setdefault(row['intent'],dict(rows=0,expected=0,created_correct=0,extra=0,missed=0));by['rows']+=1;by['expected']+=expected;by['created_correct']+=min(len(auto),expected);by['extra']+=max(0,len(auto)-expected);by['missed']+=max(0,expected-len(auto))
  out['valid_suggestions' if g else 'invalid_suggestions']+=len(suggest)
  out['assignee_evaluated']+=len(auto);out['assignee_correct']+=sum(t.get('assignee')=='owner' for t in auto)
  notices=len(f.jobs())
  if not g:out['negative_rows']+=1;out['false_notifications']+=notices
  if (len(auto)!=expected or not g and (tasks or notices)) and len(out['failures'])<60:
   out['failures'].append(dict(id=row['id'],intent=row['intent'],expected=expected,auto=len(auto),suggestions=len(suggest),notices=notices,reason=getattr(f.store.memory,'last_reason',None)))
 finally:f.doCleanups()
for name in ('classifier','model_actionability','pipeline'):
 if out[name] is not None:out[name]=metrics(out[name])
lat.sort();out.update(latency_seconds={f'p{q}':lat[min(len(lat)-1,math.ceil(len(lat)*q/100)-1)] for q in (50,95,99)},cpu_seconds=time.process_time()-cpu,seconds=time.perf_counter()-started,peak_rss_mib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024)
out['false_notifications_per_1000_negative']=1000*out['false_notifications']/max(1,out['negative_rows'])
out['assignee_accuracy_created']=out['assignee_correct']/max(1,out['assignee_evaluated'])
out['suggestion_precision']=out['valid_suggestions']/(out['valid_suggestions']+out['invalid_suggestions']) if out['valid_suggestions']+out['invalid_suggestions'] else None
out['hashes']={name:hashlib.sha256((ROOT/'nlp/v3'/name).read_bytes()).hexdigest() for name in ('dataset-v3.jsonl','holdout-v3.jsonl')}
out['limitations']='Synthetic family-disjoint, recurring action frames. Classifier-only rows include context-dependent joined messages; use handler pipeline for those. Model binary score is not calibrated live confidence. Timing includes concurrent soak on this host.'
a.output.write_text(json.dumps(out,indent=2)+'\n');print(json.dumps({k:v for k,v in out.items() if k not in ('failures','by_intent')},indent=2))
