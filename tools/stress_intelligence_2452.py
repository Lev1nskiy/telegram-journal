"""Bounded persistent multi-profile dialog stress; synthetic ordinary/task traffic."""
import argparse,json,math,resource,sys,time
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
p=argparse.ArgumentParser();p.add_argument('--source',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args();sys.path.insert(0,str(a.source))
from qa.test_intelligent_memory import MemoryTest
clock=patch('time.time',new=lambda:1796032800)
clock.start()
ORDINARY=['За окном опять пасмурно','Сейчас дома спокойно','Спасибо за помощь','Вчера долго гуляли','Пока всё нормально','Вечером посмотрели фильм','Как-нибудь разберусь с планами','Мы всегда так делаем','Уже едем домой','Вот бы получилось побывать там']
report={'synthetic_only':True,'source':str(a.source),'runs':[],'limitations':'Five real encrypted profiles, deterministic chat traffic, no Telegram/Groq. Queue is inspected and drained between batches; not a production throughput estimate.'}
for n in (1000,5000,10000):
 fixtures=[];samples=[];fp=expected=created=0;cpu=time.process_time();start=time.perf_counter()
 try:
  for i in range(5):
   f=MemoryTest('test_undated_request_owner_commitment_and_peer_delegation');f.setUp();f.clock.stop();f.clear();fixtures.append(f)
  for i in range(n):
   f=fixtures[i%5];before=len(f.tasks());is_task=i%200==0
   text=f'Проверь тестовый узел {i}' if is_task else ORDINARY[(i//5)%len(ORDINARY)]
   t=time.perf_counter();f.send(text,mid=i+1);samples.append(time.perf_counter()-t)
   after=len(f.tasks());expected+=is_task;created+=max(0,after-before) if is_task else 0
   if not is_task:fp+=len(f.jobs())
   f.clear()
  states=[]
  for f in fixtures:
   ids=[r['id'] for r in f.tasks()];f.account.close();f.open();states.append(ids==[r['id'] for r in f.tasks()] and f.store.db.execute('PRAGMA integrity_check').fetchone()==('ok',))
  samples.sort();report['runs'].append(dict(messages=n,profiles=5,expected_tasks=expected,created_tasks=created,false_notifications=fp,false_per_1000_ordinary=1000*fp/(n-expected),restart_integrity=all(states),duplicates=sum(len(f.tasks())-len({t['id'] for t in f.tasks()}) for f in fixtures),seconds=time.perf_counter()-start,cpu_seconds=time.process_time()-cpu,latency_seconds={f'p{q}':samples[math.ceil(len(samples)*q/100)-1] for q in (50,95,99)},peak_rss_mib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024))
  a.output.write_text(json.dumps(report,indent=2)+'\n');print(n,'complete',flush=True)
 finally:
  for f in reversed(fixtures):f.doCleanups()
clock.stop()
