"""Frozen synthetic handler-to-outbox evaluation, identical corpus for both versions."""
import argparse,hashlib,json,sys,tempfile,time
from pathlib import Path
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]


def main():
 p=argparse.ArgumentParser();p.add_argument('--source',type=Path,required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--adjudicated',action='store_true');a=p.parse_args()
 sys.path.insert(0,str(a.source))
 import bot_22_experimental as b
 from cryptography.fernet import Fernet
 data=ROOT/'nlp/stability-2451.jsonl';rows=[json.loads(v) for v in data.read_text().splitlines()]
 adjudication=json.loads((ROOT/'nlp/stability-2451-adjudication.json').read_text()) if a.adjudicated else {}
 for row in rows:
  if row['id'] in adjudication:row.update({k:v for k,v in adjudication[row['id']].items() if k!='reason'})
 totals={'tp':0,'fp':0,'fn':0,'tn':0,'valid_proposals':0,'invalid_proposals':0,'false_notifications':0,'negative_messages':0,
         'assignee_correct':0,'assignee_evaluated':0,'temporal_correct':0,'temporal_evaluated':0,'explicit_tp':0,'explicit_total':0,'indirect_tp':0,'indirect_total':0}
 failures=[];stamp=1796032800
 with patch('time.time',return_value=stamp),tempfile.TemporaryDirectory() as folder:
  for row in rows:
   account=b.open_profile(Path(folder)/(row['id']+'.sqlite3'),Fernet.generate_key());s=account.store
   try:
    with s.db:
     s.put(11,'owner');s.put(True,'conn','synthetic')
     message={'message_id':1,'date':stamp,'business_connection_id':'synthetic','chat':{'id':22,'type':'private'},
              'from':{'id':11 if row['role']=='owner' else 22},'text':row['text']}
     b.handle(s,{'business_message':message},None,None,received_at=stamp)
    tasks=s.memory.rows(11);auto=[t for t in tasks if t['status']!='NEEDS_CONFIRMATION'];proposals=[t for t in tasks if t['status']=='NEEDS_CONFIRMATION']
    expected=row['expected_count'];g=row['label']=='positive'
    totals['tp']+=min(len(auto),expected);totals['fp']+=max(0,len(auto)-expected);totals['fn']+=max(0,expected-len(auto));totals['tn']+=not g and not tasks
    totals['valid_proposals' if g else 'invalid_proposals']+=len(proposals)
    notices=s.db.execute('SELECT count(*) FROM queue').fetchone()[0]
    if not g:totals['negative_messages']+=1;totals['false_notifications']+=notices
    if g:
     totals['assignee_correct']+=sum(t.get('assignee')==row['expected_assignee'] for t in auto)
     totals['assignee_evaluated']+=len(auto)
     key='indirect' if row.get('intent_family')=='request' else 'explicit'
     totals[key+'_tp']+=min(len(auto),expected);totals[key+'_total']+=expected
    if 'due_delta' in row:
     totals['temporal_evaluated']+=1
     totals['temporal_correct']+=bool(auto and auto[0].get('due')==stamp+row['due_delta'])
    if len(auto)!=expected or (not g and (tasks or notices)):
     failures.append({'id':row['id'],'expected_count':expected,'actual_auto':len(auto),'actual_proposals':len(proposals),'notices':notices})
   finally:account.close()
 precision=totals['tp']/max(1,totals['tp']+totals['fp']);recall=totals['tp']/max(1,totals['tp']+totals['fn'])
 report={'format':1,'synthetic_only':True,'frozen_sha256':hashlib.sha256(data.read_bytes()).hexdigest(),'rows':len(rows),'totals':totals,
         'auto_precision':precision,'auto_recall':recall,'auto_f1':2*precision*recall/max(1e-12,precision+recall),
         'false_positive_rate':totals['fp']/max(1,totals['negative_messages']),
         'false_negative_rate':totals['fn']/max(1,totals['tp']+totals['fn']),
         'proposal_precision':totals['valid_proposals']/(totals['valid_proposals']+totals['invalid_proposals']) if totals['valid_proposals']+totals['invalid_proposals'] else None,
         'adjudicated_labels':sorted(adjudication),
         'false_notifications_per_1000_negative':1000*totals['false_notifications']/max(1,totals['negative_messages']),
         'assignee_accuracy_on_created':totals['assignee_correct']/max(1,totals['assignee_evaluated']),
         'temporal_accuracy_explicit_gold':totals['temporal_correct']/max(1,totals['temporal_evaluated']),
         'explicit_recall':totals['explicit_tp']/max(1,totals['explicit_total']),
         'indirect_recall':totals['indirect_tp']/max(1,totals['indirect_total']),
         'failures':failures,'scope':'fresh synthetic holdout of 106 rows; author labels and handler-to-outbox, not independent live conversations'}
 a.output.write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report))


if __name__=='__main__':main()
