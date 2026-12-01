"""Compare an identical fixed regression corpus on a selected checkout (not holdout)."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import time

p=argparse.ArgumentParser();p.add_argument('--source',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
args=p.parse_args();sys.path.insert(0,str(args.source.resolve()))
from qa import test_cross_message_v3 as cf
from datetime import datetime
from zoneinfo import ZoneInfo

cases=[('Купи молоко, отправь документы, оплати интернет',3,[False,False,False]),
       ('Купи молоко отправь документы оплати интернет',3,[False,False,False]),
       ('Купи молоко пришли документы оплати интернет',3,[False,False,False]),
       ('Купи мидии, отправь документы завтра в 15:00, оплати квартиру',3,[False,True,False]),
       ('Купи молоко и хлеб, потом отправь документы',2,[False,False]),
       ('Купи молоко, хлеб и яйца',1,[False]),('Сходи в магазин и купи молоко',1,[False]),
       ('Завтра купи молоко и отправь документы',2,[True,True]),
       ('Если бы мы отправили документы',0,[]),('Иди нахуй',0,[])]
test=cf.CrossMessageTest();outcomes=[];start=time.perf_counter()
for source in ('text','voice'):
 for text,count,deadlines in cases:
  f=test.fixture()
  try:
   test.feed(f,text,source,1);rows=f.tasks();actual=[bool(t.get('due')) for t in rows]
   outcomes.append({'group':'segmentation','source':source,'text':text,'expected_count':count,'actual_count':len(rows),
                    'expected_deadlines':deadlines,'actual_deadlines':actual,'pass':len(rows)==count and actual==deadlines})
  finally:f.doCleanups()
for first in ('text','voice'):
 for second in ('text','voice'):
  for phrase,hour,minute in [('Завтра в 15:00',15,0),('Завтра в полтретьего дня',14,30)]:
   f=test.fixture()
   try:
    test.feed(f,'Отправь документы',first,1);ident=f.tasks()[0]['id'];f.now+=5
    test.feed(f,phrase,second,2);rows=f.tasks();due=rows[0].get('due') if len(rows)==1 else None
    local=datetime.fromtimestamp(due,ZoneInfo('Europe/Moscow')) if due else None
    success=bool(local and (local.day,local.hour,local.minute)==(2,hour,minute) and rows[0]['id']==ident)
    outcomes.append({'group':'cross_message','first':first,'second':second,'phrase':phrase,'pass':success,'due':due})
   finally:f.doCleanups()
test.doCleanups()
report={'format':1,'kind':'synthetic regression; mock ASR; not independent holdout','source':str(args.source),
        'corpus_sha256':hashlib.sha256(json.dumps(cases,ensure_ascii=False).encode()).hexdigest(),
        'total':len(outcomes),'pass':sum(o['pass'] for o in outcomes),'seconds':time.perf_counter()-start,'outcomes':outcomes}
args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print(json.dumps({k:v for k,v in report.items() if k!='outcomes'},ensure_ascii=False))
