"""Frozen MT gold through the real encrypted handler; no parser-derived deadlines.

Action identity is aligned by lemma overlap, not list position: a missed first action
must not manufacture leakage on all following actions. Segmentation metrics measure
persisted action recovery, not a claim of exact character-boundary F1.
"""
import argparse,hashlib,json,re,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
parser=argparse.ArgumentParser();parser.add_argument('--source',type=Path,default=ROOT);parser.add_argument('--splits',default='validation');parser.add_argument('--limit',type=int,default=0);parser.add_argument('--output',type=Path,required=True);a=parser.parse_args()
sys.path.insert(0,str(a.source))
from qa.test_intelligent_memory import MemoryTest
from journal_nlp import morphology,normalize
STOP={'в','на','к','до','по','за','с','и','а','но','я','ты','мы','э','ну','завтра','сегодня','послезавтра','час','день','вечер','утро','пятница','четверг','три','два','пять'}
def signature(text):
 result=set()
 for i,w in enumerate(re.findall(r'[а-яa-z]+',normalize(text))):
  if w in STOP:continue
  variants=morphology(w);p=variants[0] if variants else None
  if i==0 and variants:p=next((v for v in variants if v[1] in ('VERB','INFN')),p)
  lemma=p[0] if p else w
  if lemma not in STOP:result.add(lemma)
 return result

def align(gold,actual):
 pairs=[]
 for i,g in enumerate(gold):
  left=signature(g['text'])
  for j,t in enumerate(actual):
   right=signature(t['body']);score=len(left&right)/max(1,len(left|right))
   if score>=.4:pairs.append((score,i,j))
 used_g=set();used_a=set();matches=[]
 for score,i,j in sorted(pairs,reverse=True):
  if i not in used_g and j not in used_a:matches.append((i,j));used_g.add(i);used_a.add(j)
 return matches,used_g,used_a

rows=[json.loads(v) for v in (ROOT/'nlp/v3/multitask-v3.jsonl').read_text().splitlines()]
rows=[r for r in rows if r['split'] in a.splits.split(',')];rows=rows[:a.limit] if a.limit else rows
count_correct=temporal_correct=expected_actions=predicted_actions=leak=merge=split=duplicates=matched=deadline_tp=deadline_gold=deadline_pred=assignee_correct=0
failures=[];categories={};start=time.perf_counter()
for row in rows:
 f=MemoryTest('test_undated_request_owner_commitment_and_peer_delegation');f.setUp()
 try:
  f.now=row['stamp']
  with f.store.db:
   f.store.put({'mode':'active','cid':'abc','since':f.now-1,'days':30},'ja_policy',11,22)
   f.store.put(f.now-1,'memory_enabled',11,22)
  f.command('/timezone '+row['zone']);f.clear()
  f.send(row['text'],sender=11 if row['role']=='owner' else 22,mid=1)
  actual=f.tasks();gold=row['actions'];expected_actions+=len(gold);predicted_actions+=len(actual)
  count_correct+=len(actual)==len(gold);merge+=len(actual)<len(gold);split+=len(actual)>len(gold)
  pairs,used_g,used_a=align(gold,actual);matched+=len(pairs)
  row_correct=0
  for gi,ti in pairs:
   g,t=gold[gi],actual[ti];correct=g['expected_due']==t.get('due');temporal_correct+=correct;row_correct+=correct
   leak+=g['expected_due'] is None and t.get('due') is not None
   deadline_tp+=g['expected_due'] is not None and correct
   assignee_correct+=g['assignee']==t.get('assignee')
  leak+=sum(t.get('due') is not None for j,t in enumerate(actual) if j not in used_a)
  deadline_gold+=sum(g['expected_due'] is not None for g in gold);deadline_pred+=sum(t.get('due') is not None for t in actual)
  f.send(row['text'],sender=11 if row['role']=='owner' else 22,mid=1)
  duplicates+=len(f.tasks())!=len(actual)
  ok=len(actual)==len(gold)==len(pairs)==row_correct
  c=categories.setdefault(row['category'],{'rows':0,'passed':0});c['rows']+=1;c['passed']+=ok
  if not ok and len(failures)<40:failures.append({'id':row['id'],'category':row['category'],'expected_count':len(gold),'actual_count':len(actual),'matched':len(pairs),'expected_due':[g['expected_due'] for g in gold],'actual_due':[t.get('due') for t in actual]})
 finally:f.doCleanups()
p=matched/max(1,predicted_actions);r=matched/max(1,expected_actions)
report={'synthetic_only':True,'splits':a.splits,'rows':len(rows),'expected_actions':expected_actions,'predicted_actions':predicted_actions,'matched_actions':matched,
 'action_count_exact_accuracy':count_correct/max(1,len(rows)),'segmentation_precision':p,'segmentation_recall':r,'segmentation_f1':2*p*r/max(1e-12,p+r),
 'segmentation_scope':'persisted action recovery using lemma-overlap alignment; exact character-boundary F1 NOT MEASURED',
 'temporal_binding_accuracy':temporal_correct/max(1,expected_actions),'deadline_tp':deadline_tp,'deadline_gold':deadline_gold,'deadline_predicted':deadline_pred,
 'deadline_precision':deadline_tp/deadline_pred if deadline_pred else None,'deadline_recall':deadline_tp/deadline_gold if deadline_gold else None,
 'deadline_leakage':leak,'deadline_leakage_rate':leak/max(1,predicted_actions),'assignee_accuracy_on_matched':assignee_correct/max(1,matched),
 'false_merge_rate':merge/max(1,len(rows)),'false_split_rate':split/max(1,len(rows)), 'duplicate_cases':duplicates,
 'categories':categories,'failures':failures,'seconds':time.perf_counter()-start,
 'dataset_sha256':hashlib.sha256((ROOT/'nlp/v3/multitask-v3.jsonl').read_bytes()).hexdigest()}
a.output.write_text(json.dumps(report,indent=2)+'\n');print(json.dumps({k:v for k,v in report.items() if k!='failures'},indent=2))
