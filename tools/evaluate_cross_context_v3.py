"""Whole encrypted pipeline benchmark for dialog state, not classifier-only scores."""
import argparse,hashlib,json,math,resource,sys,time
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
p=argparse.ArgumentParser();p.add_argument('--source',type=Path,default=ROOT);p.add_argument('--splits',default='validation');p.add_argument('--depth',type=int,default=20);p.add_argument('--ablate',action='store_true');p.add_argument('--output',type=Path,required=True);p.add_argument('--limit',type=int,default=0);a=p.parse_args();sys.path.insert(0,str(a.source))
from qa.test_voice_intelligence import VoiceProfileTest
rows=[json.loads(v) for v in (ROOT/'nlp/v3/cross-context-v3.jsonl').read_text().splitlines()];rows=[r for r in rows if r['split'] in a.splits.split(',')]
if a.limit:rows=rows[:a.limit]
if a.ablate:
 from memory_context_v3 import CrossMessageContext
 patch.object(CrossMessageContext,'handle',return_value=False).start();patch.object(CrossMessageContext,'after',return_value=None).start()
start=time.perf_counter();cpu=time.process_time();lat=[];tp=fp=fn=targets=correct_target=correct_time=wrong_sibling=duplicates=count_correct=notice_correct=negative=false_update=0;failures=[]
for r in rows:
 f=VoiceProfileTest('test_success_same_memory_source_and_dedup');f.setUp();f.now=r['stamp'];f.clock.stop()
 clock=patch('time.time',new=lambda:f.now);clock.start();initial=[];notices=0
 try:
  with f.store.db:
   f.store.put({'mode':'active','cid':'abc','since':f.now-1,'days':30},'ja_policy',11,22);f.store.put(f.now-1,'memory_enabled',11,22);f.store.put([a.depth,1],'memory_context',11,22)
  f.prepare();f.command('/timezone '+r['zone']);f.clear()
  for mid,msg in enumerate(r['messages'],1):
   f.now=r['stamp']+msg['delta'];sender=11 if msg['role']=='owner' else 22;t=time.perf_counter()
   if msg['source']=='voice':
    f.voice_event(mid=mid,sender=sender);job=f.claim()
    if job:
     with f.store.db:f.voice.complete(job[0],job[1],msg['text'],'GOOD',f.now)
   else:f.send(msg['text'],mid=mid,sender=sender)
   lat.append(time.perf_counter()-t);notices+=len(f.jobs());f.clear()
   if mid==1 and r['category']!='no_target':initial=[dict(t) for t in f.tasks()]
  final=f.tasks();byid={t['id']:t for t in final};index=r['target_index'];old=initial[index] if index is not None and index<len(initial) else None;item=byid.get(old['id']) if old else None
  def semantic(t):return (t['body'],t.get('due'),t['status'],t.get('assignee'))
  changed=[t for t in initial if t['id'] in byid and semantic(t)!=semantic(byid[t['id']])]
  actual_change=bool(changed or len(final)!=len(initial));expected=r['expected_changed']
  ok=(len(final)==r['expected_count'])
  if expected:
   targets+=1;good=bool(item and item.get('due')==r['new_due'] and item['status']==r['target_status'] and (not r['content_fragment'] or r['content_fragment'] in item['body']))
   correct_target+=bool(item and len(changed)==1 and changed[0]['id']==item['id']);correct_time+=bool(item and item.get('due')==r['new_due'])
   tp+=good;fn+=not good;fp+=actual_change and not good;ok &= good
   sibling=any(t['id']!=old['id'] and t['id'] in byid and semantic(t)!=semantic(byid[t['id']]) for t in initial) if old else bool(changed)
   wrong_sibling+=sibling;ok &= not sibling
  else:
   negative+=1;false_update+=actual_change;fp+=actual_change;ok &= not actual_change
  count_correct+=len(final)==r['expected_count'];notice_correct+=notices==r['expected_notifications'];ok &= notices==r['expected_notifications']
  # Repeated last update cannot add tasks, revisions, or notifications.
  before=[(t['id'],t['revision']) for t in final];last=r['messages'][-1];mid=len(r['messages']);sender=11 if last['role']=='owner' else 22
  if last['source']=='voice':f.voice_event(mid=mid,sender=sender)
  else:f.send(last['text'],mid=mid,sender=sender)
  duplicate=before!=[(t['id'],t['revision']) for t in f.tasks()] or bool(f.jobs());duplicates+=duplicate;ok &= not duplicate
  if not ok and len(failures)<40:failures.append(dict(id=r['id'],category=r['category'],expected_count=r['expected_count'],actual_count=len(final),expected_due=r['new_due'],actual_due=item.get('due') if item else None,expected_notices=r['expected_notifications'],actual_notices=notices))
 finally:f.doCleanups();clock.stop()
lat.sort();report=dict(synthetic_only=True,source=str(a.source),ablated=a.ablate,depth=a.depth,splits=a.splits,rows=len(rows),expected_changes=targets,true_updates=tp,false_updates=fp,missed_updates=fn,reference_accuracy=correct_target/max(1,targets),enrichment_precision=tp/max(1,tp+fp),enrichment_recall=tp/max(1,tp+fn),temporal_accuracy_on_changed=correct_time/max(1,targets),negative_rows=negative,false_update_rate=false_update/max(1,negative),wrong_sibling_rows=wrong_sibling,duplicate_rows=duplicates,task_count_accuracy=count_correct/max(1,len(rows)),notification_count_accuracy=notice_correct/max(1,len(rows)),latency_seconds={f'p{q}':lat[math.ceil(len(lat)*q/100)-1] for q in (50,95,99)},seconds=time.perf_counter()-start,cpu_seconds=time.process_time()-cpu,peak_rss_mib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,failures=failures,dataset_sha256=hashlib.sha256((ROOT/'nlp/v3/cross-context-v3.jsonl').read_bytes()).hexdigest(),limitations='Controlled factored dialogs, same-developer labels. Mock VoiceProfile completion, no real Groq or client Live QA. Reference accuracy conditional on expected changes; all pipeline misses count. No claim of human-independent audit.')
a.output.write_text(json.dumps(report,indent=2)+'\n');print(json.dumps({k:v for k,v in report.items() if k!='failures'},indent=2))
