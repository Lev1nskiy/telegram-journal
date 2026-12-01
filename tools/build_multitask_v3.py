"""Structured synthetic MT gold: no calls to the runtime segmenter or temporal parser."""
import hashlib,json,re,sys
from pathlib import Path
from datetime import datetime,timedelta,timezone
from zoneinfo import ZoneInfo
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tools.build_memory_v3 import FRAMES
ROOT=Path(__file__).resolve().parents[1];F=ROOT/'nlp/v3'
STAMP=int(datetime(2026,11,30,6,tzinfo=timezone.utc).timestamp())


def main():
 frames=[v.split('|') for v in FRAMES.splitlines()];rows=[];seen=set()
 for category in ('independent','different_dates','local_date','shared_date','ambiguous','asr','mixed'):
  for i in range(len(frames)):
   for shift in range(1,11):
    for variant in range(4):
     role='peer' if variant%2==0 else 'owner';zone='Europe/Moscow' if variant<2 else 'Asia/Yekaterinburg'
     n=2+(i+shift+variant)%4
     selected=[frames[(i+j*shift)%len(frames)] for j in range(n)]
     if len({f[3] for f in selected})!=n:continue
     actions=[]
     for j,(imp,inf,fut,obj) in enumerate(selected):
      when='';due=None;binding='none'
      if category=='different_dates':
       day,hour=((0,12),(1,15),(2,16),(3,17),(4,18))[j]
       when=('сегодня' if day==0 else 'завтра' if day==1 else 'послезавтра' if day==2 else 'в четверг' if day==3 else 'в пятницу')+f' в {hour}:00'
       local=datetime(2026,11,30,hour,tzinfo=ZoneInfo(zone))+timedelta(days=day);due=int(local.timestamp());binding='local'
      if category=='local_date' and j==n//2:
       when='завтра в 15:00';due=int(datetime(2026,12,1,15,tzinfo=ZoneInfo(zone)).timestamp());binding='local'
      if category=='shared_date':
       due=int(datetime(2026,12,4,18,tzinfo=ZoneInfo(zone)).timestamp());binding='shared';when='До пятницы в 18:00'
      text=(imp if role=='peer' else fut)+' '+obj
      if when and category!='shared_date':text+=' '+when
      if category=='ambiguous':binding='ambiguous'
      if category=='ambiguous' and j==n-1:when='в три часа';text+=' '+when
      actions.append({'text':text,'action':inf+' '+obj,'intent':'instruction' if role=='peer' else 'commitment','assignee':'owner',
         'expected_decision':'create','expected_due':due,'temporal_expression':when or None,'binding':binding})
     separator=' ' if category in ('asr','ambiguous') else ', ' if variant<2 else '; '
     prefix='До пятницы в 18:00 выполни все задачи: ' if category=='shared_date' else 'Э ну ' if category=='asr' else 'Отстань уже, ' if category=='mixed' else ''
     # Shared header is an instruction; do not generate it with first-person commitments.
     if category=='shared_date' and role=='owner':continue
     message=prefix;cursor=len(prefix)
     for j,a in enumerate(actions):
      if j:message+=separator;cursor+=len(separator)
      a['start']=cursor;message+=a['text'];cursor+=len(a['text']);a['end']=cursor
     if category=='mixed':message+=', может ещё подумаю'
     key=(re.sub(r'\W+',' ',message.lower()).strip(),role,zone)
     if key in seen:continue
     seen.add(key);family=category+':'+str(variant)
     split=('train','validation','test','holdout')[int(hashlib.sha256(family.encode()).hexdigest()[:8],16)%4]
     rows.append({'id':hashlib.sha256((message+role+zone).encode()).hexdigest()[:20],'family':family,'split':split,'category':category,
                  'text':message,'role':role,'zone':zone,'stamp':STAMP,'expected_count':n,'actions':actions,
                  'shared_deadline':category=='shared_date','ambiguous_binding':category=='ambiguous','synthetic_only':True})
 # Object lists and goal clauses are independently authored negative split controls.
 controls=[('Купи молоко, хлеб и яйца','купить продукты'),('Отправь PDF и презентацию','отправить документы'),
           ('Сходи в магазин, чтобы купить продукты','сходить в магазин'),('Проверь сервер, базу и очередь','проверить инфраструктуру')]
 for i,(text,action) in enumerate(controls):
  rows.append({'id':'control-'+str(i),'family':'object_control:'+str(i),'split':'holdout','category':'objects_or_goal','text':text,'role':'peer',
   'zone':'Europe/Moscow','stamp':STAMP,'expected_count':1,'actions':[{'text':text,'start':0,'end':len(text),'action':action,'intent':'instruction',
   'assignee':'owner','expected_decision':'create','expected_due':None,'temporal_expression':None,'binding':'none'}],
   'shared_deadline':False,'ambiguous_binding':False,'synthetic_only':True})
 rows.sort(key=lambda r:r['id']);raw=''.join(json.dumps(r,ensure_ascii=False,sort_keys=True)+'\n' for r in rows)
 path=F/'multitask-v3.jsonl'
 if path.exists():assert path.read_text()==raw,'Frozen MT benchmark cannot change after evaluation'
 path.write_text(raw)
 from collections import Counter
 card={'rows':len(rows),'sha256':hashlib.sha256(raw.encode()).hexdigest(),'splits':dict(Counter(r['split'] for r in rows)),
       'categories':dict(Counter(r['category'] for r in rows)),'families':len({r['family'] for r in rows}),
       'gold_source':'Structured action slots and independent datetime arithmetic; no runtime parser used',
       'limitations':'Controlled factored combinations, not independently authored natural conversations; sparse object/goal controls, no claim of 15000 diverse natural utterances.'}
 (F/'multitask-card.json').write_text(json.dumps(card,indent=2)+'\n');print(json.dumps(card,indent=2))

if __name__=='__main__':main()
