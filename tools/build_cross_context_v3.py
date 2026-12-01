"""Structured synthetic dialog gold, authored without using runtime outputs."""
import hashlib,json,sys
from datetime import datetime,timezone
from zoneinfo import ZoneInfo
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tools.build_memory_v3 import FRAMES
frames=[r.split('|') for r in FRAMES.splitlines()]
rows=[]
for category in ('set_deadline','move_deadline','content','chained_time','named_multitask','ambiguous','topic_shift','no_target','cancel','complete','unrelated_subject'):
 for index,frame in enumerate(frames):
  imp,inf,fut,obj=frame
  for modalities in ('text,text','text,voice','voice,text','voice,voice','text,voice,text','voice,text,voice'):
   for zone in ('Europe/Moscow','Asia/Yekaterinburg'):
    source=modalities.split(',');stamp=int(datetime(2026,12,1,9,tzinfo=ZoneInfo(zone)).timestamp());due=int(datetime(2026,12,2,15,tzinfo=ZoneInfo(zone)).timestamp())
    messages=[{'role':'peer','text':imp+' '+obj,'source':source[0],'delta':0}];count=1;target=0;old_due=None;new_due=None;expected_status='PENDING';changed=False;notice_count=1;content=None
    if category=='move_deadline':messages[0]['text']+=' завтра в 18:00';old_due=int(datetime(2026,12,2,18,tzinfo=ZoneInfo(zone)).timestamp())
    if category in ('set_deadline','move_deadline','chained_time'):
     text='Только завтра до трёх часов дня';new_due=due;expected_status='SCHEDULED';changed=True;notice_count+=1
    elif category=='content':text='Только в PDF';content='PDF';changed=True;notice_count+=1
    elif category=='named_multitask':
     other=frames[(index+7)%len(frames)];third=frames[(index+13)%len(frames)]
     messages[0]['text']=imp+' '+obj+', '+other[0]+' '+other[3]+', '+third[0]+' '+third[3]
     text=other[3]+' нужны завтра в 15:00';target=1;count=3;new_due=due;expected_status='SCHEDULED';changed=True;notice_count=4
    elif category=='ambiguous':
     other=frames[(index+7)%len(frames)];messages[0]['text']+=', '+other[0]+' '+other[3];text='Только завтра до трёх часов дня';count=2;notice_count=2;target=None
    elif category=='topic_shift':
     messages.append({'role':'peer','text':'Вчера долго гуляли у набережной','source':'text','delta':3});text='Только завтра до трёх часов дня';target=None
    elif category=='no_target':messages=[];text='Только завтра до трёх часов дня';count=0;target=None;notice_count=0
    elif category=='cancel':text='Отбой';changed=True;expected_status='CANCELLED';notice_count+=1
    elif category=='complete':text='Готово';changed=True;expected_status='COMPLETED';notice_count+=1
    elif category=='unrelated_subject':text='Список овощей нужен завтра в 15:00';target=None
    messages.append({'role':'owner' if category=='complete' else 'peer','text':'Только завтра' if category=='chained_time' else text,'source':source[1],'delta':5})
    if category=='chained_time':
     messages.append({'role':'peer','text':'До трёх часов дня','source':source[-1],'delta':8});notice_count=3
    elif len(source)==3:
     messages.append({'role':'owner','text':'Хорошо','source':source[2],'delta':8})
    # Gold describes the target action and siblings separately, no runtime-derived dates.
    family=category+':'+modalities;split=('train','validation','test','holdout')[int(hashlib.sha256(family.encode()).hexdigest()[:8],16)%4]
    raw=json.dumps([category,index,modalities,zone]);rows.append({'id':hashlib.sha256(raw.encode()).hexdigest()[:20],'family':family,'split':split,'category':category,'zone':zone,'stamp':stamp,'messages':messages,
      'expected_count':count,'target_index':target,'expected_changed':changed,'old_due':old_due,'new_due':new_due,'target_status':expected_status,'content_fragment':content,'expected_notifications':notice_count,'synthetic_only':True})
rows.sort(key=lambda r:r['id']);raw=''.join(json.dumps(r,ensure_ascii=False,sort_keys=True)+'\n' for r in rows);path=ROOT/'nlp/v3/cross-context-v3.jsonl'
if path.exists():assert path.read_text()==raw,'Frozen dialog dataset changed'
path.write_text(raw)
from collections import Counter
card={'rows':len(rows),'sha256':hashlib.sha256(raw.encode()).hexdigest(),'splits':dict(Counter(r['split'] for r in rows)),'categories':dict(Counter(r['category'] for r in rows)),
 'gold':'Authored dialog transitions, role/action slots, independent zone-aware datetime arithmetic',
 'limitations':'6336 controlled factored scenarios; 48 recurring action frames and source-format families, not 20000 independently authored conversations. Split family-disjoint, lexical reuse remains. Reverse completion/midnight/revoke/restart have separate end-to-end tests.'}
(ROOT/'nlp/v3/cross-context-card.json').write_text(json.dumps(card,indent=2)+'\n');print(json.dumps(card))
