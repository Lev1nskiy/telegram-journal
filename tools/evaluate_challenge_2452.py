"""Small newly authored synthetic challenge, frozen before first output inspection.
Same developer authors labels and implementation: not an independent external audit.
"""
import json,hashlib,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from qa.test_intelligent_memory import MemoryTest
CASES={
 'ignore_peer':[
 'Сегодня весь район стоял в пробке','Скоро будем ужинать дома','Ну давай, до связи','Спасибо, отдыхайте спокойно',
 'Не волнуйся, мы уже дома','Слышишь, это вообще забавно','Нам бы такой отпуск когда-нибудь','Обычно пропуск надо показывать охране',
 'Ключ приходится вводить при каждом подключении','Он должен забрать заказ вечером','Она обещала проверить таблицу',
 'В фильме сказали: перезапусти сервер завтра','Если бы удалось завтра сдать экзамен','Не отправляй эту заявку',
 'Отчёт уже передали руководителю','Работаем как обычно','Мы сейчас обсуждаем кино','Я завтра заберу посылку',
 'Какой же красивый закат','Тебе понравилось выступление?','Почему ты заплатишь за билет?','Это инструкция: надо выбрать папку'],
 'ignore_owner':[
 'Фиг его знает, ещё прикину','Пока не уверена, возьмусь ли за ремонт','Наверное обновлю драйвер потом',
 'Как-нибудь уточню расписание у диспетчера','Не обещаю, но перезапущу запасной сервис','Может, закажу запчасть в понедельник',
 'Я уже оплатил абонемент','Я боюсь что завтра потеряю документы','Отправь мне новую анкету','Купи пожалуйста батарейки',
 'Сейчас смотрю на готовый чертёж','Вчера только обсуждали поездку'],
 'create_peer':[
 'Заполни заявку на пропуск','Согласуй чертёж с инженером','Перепроверь таблицу расходов','Закажи фильтр для кондиционера',
 'Зарегистрируй тестовый домен','Пришли подтверждение бронирования','Не забудь передать справку завтра',
 'Сможешь распечатать инструкцию?','Не могла бы ты забрать заявление?','Ты загрузишь фотографии вечером?',
 'Не затруднит вас проверить анкету?','Перепаяй разъём на плате','Убей зависший процесс на тестовом сервере',
 'Блять, оплати абонемент завтра','Проверь датчик отправь лог забери распечатку'],
 'create_owner':[
 'Я завтра отправлю счёт','Завтра точно подготовлю сводку','Обещаю, распечатаю инструкцию',
 'Я заберу посылку вечером','Я пришлю расписание через час','Заебался, завтра обновлю драйвер',
 'Напомни через час проверить резервную копию','Напомни мне завтра забрать справку'],
}
rows=[]
for category,texts in CASES.items():
 for text in texts:
  rows.append(dict(id=hashlib.sha256((category+text).encode()).hexdigest()[:16],text=text,role=category.rsplit('_',1)[1],expected_count=3 if text=='Проверь датчик отправь лог забери распечатку' else int(category.startswith('create'))))
raw=''.join(json.dumps(r,ensure_ascii=False,sort_keys=True)+'\n' for r in rows);path=ROOT/'nlp/v3/challenge-2452.jsonl'
if path.exists():assert path.read_text()==raw,'Frozen challenge changed'
path.write_text(raw);results=[];tp=fp=fn=tn=notices=negative=0
for row in rows:
 f=MemoryTest('test_undated_request_owner_commitment_and_peer_delegation');f.setUp()
 try:
  f.clear();f.send(row['text'],sender=11 if row['role']=='owner' else 22)
  tasks=f.tasks();created=sum(t['status']!='NEEDS_CONFIRMATION' for t in tasks);expected=row['expected_count'];queued=len(f.jobs())
  tp+=min(created,expected);fp+=max(0,created-expected);fn+=max(0,expected-created);tn+=expected==0 and created==0
  if not expected:negative+=1;notices+=queued
  results.append(dict(id=row['id'],expected=expected,created=created,all_tasks=len(tasks),notices=queued,pass_case=created==expected and (expected>0 or not tasks and not queued)))
 finally:f.doCleanups()
p=tp/max(1,tp+fp);r=tp/max(1,tp+fn)
report=dict(synthetic_only=True,rows=len(rows),frozen_sha256=hashlib.sha256(raw.encode()).hexdigest(),confusion=dict(tp=tp,fp=fp,fn=fn,tn=tn),precision=p,recall=r,f1=2*p*r/max(1e-12,p+r),false_notifications_per_1000_negative=1000*notices/max(1,negative),results=results,limitations='57 hand-authored scenarios from the same developer; added after first V3 error analysis. Small fresh challenge, not 5000 independent natural conversations, no external audit.')
Path(sys.argv[1]).write_text(json.dumps(report,indent=2)+'\n');print(json.dumps({k:v for k,v in report.items() if k!='results'}))
