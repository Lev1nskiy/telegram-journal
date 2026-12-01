"""Same encrypted archive and public search handlers on authentic source versions."""
import argparse,json,math,re,resource,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
p=argparse.ArgumentParser();p.add_argument('--source',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
sys.path.insert(0,str(a.source));from qa.test_archive_search import SearchTest
DATA=[
 ('Преподавателю переданы документы','преподавателю документы','преподаватель документ','преподаватлю докумнеты'),
 ('Разработчикам отправлены инструкции','разработчикам инструкции','разработчик инструкция','разработчкам инструкции'),
 ('Пользователям доступны настройки','пользователям настройки','пользователь настройка','пользователм настройки'),
 ('Сотрудникам выданы пропуска','сотрудникам пропуска','сотрудник пропуск','сотруднкам пропуска'),
 ('Покупателям отправлены накладные','покупателям накладные','покупатель накладная','покупателям наклданые'),
 ('Программистам переданы спецификации','программистам спецификации','программист спецификация','программистм спецификации'),
 ('Водителям приготовлены документы','водителям документы','водитель документ','водителм докумнеты'),
 ('Студентам выданы задания','студентам задания','студент задание','студенатм задания'),
 ('Менеджерам отправлены отчёты','менеджерам отчёты','менеджер отчёт','менеджерам отчтеы'),
 ('Заказчикам подготовлены презентации','заказчикам презентации','заказчик презентация','заказчикам презенатции'),
]
f=SearchTest('test_owner_only_and_scoped_search_do_not_expose_another_chat');f.setUp();queries=[]
try:
 for i,(text,exact,morph,fuzzy) in enumerate(DATA):
  for n in range(5):f.message(i*5+n+1,text=text+' · синтетический номер '+str(n))
  relevant=set(range(i*5+1,i*5+6))
  for category,query in [('normalized',exact),('exact',text),('morphology',morph),('fuzzy',fuzzy)]:queries.append((category,query,relevant))
 f.drain();runs=[];cpu=time.process_time();start_all=time.perf_counter()
 for category,query,relevant in queries:
  start=time.perf_counter();f.command('/search '+query);cards=f.drain()
  for _ in range(3):f.command('/search_next');cards+=f.drain()
  elapsed=time.perf_counter()-start;ids=[]
  for card in cards:
   if '🔎 Найдено' in card:
    m=re.search(r'№(\d+)',card)
    if m and int(m[1]) not in ids:ids.append(int(m[1]))
  hit=[int(i in relevant) for i in ids];dcg=sum(v/math.log2(k+2) for k,v in enumerate(hit[:10]));ideal=sum(1/math.log2(k+2) for k in range(min(10,len(relevant))))
  runs.append(dict(category=category,query=query,relevant=sorted(relevant),returned=ids,p5=sum(hit[:5])/5,p10=sum(hit[:10])/10,r10=sum(hit[:10])/len(relevant),mrr=next((1/(k+1) for k,v in enumerate(hit) if v),0),ndcg10=dcg/ideal,zero=not ids,seconds=elapsed))
 def aggregate(values):
  times=sorted(v['seconds'] for v in values)
  return dict(queries=len(values),**{k:sum(v[k] for v in values)/len(values) for k in ('p5','p10','r10','mrr','ndcg10','zero')},latency_seconds={f'p{q}':times[math.ceil(len(times)*q/100)-1] for q in (50,95,99)})
 report=dict(synthetic_only=True,source=str(a.source),documents=50,overall=aggregate(runs),categories={category:aggregate([v for v in runs if v['category']==category]) for category in ('exact','normalized','morphology','fuzzy')},runs=runs,cpu_seconds=time.process_time()-cpu,seconds=time.perf_counter()-start_all,peak_rss_mib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,limitations='40 controlled queries; each has five relevant documents, so maximum P@10=.5. Four pages, handler/decryption timing, no real Telegram. Semantic retrieval NOT IMPLEMENTED. Timings share host with soak.')
 a.output.write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n');print(json.dumps(report['overall']))
finally:f.doCleanups()
