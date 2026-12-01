"""Reproducible synthetic scenarios, slot-based gold; never reads private archives."""
import hashlib,json,re,random
from collections import Counter
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'nlp/v3'
FRAMES='''отправь|отправить|отправлю|договор поставщику
подготовь|подготовить|подготовлю|презентацию для совещания
оплати|оплатить|оплачу|интернет за месяц
проверь|проверить|проверю|рабочий сервер
забери|забрать|заберу|заказ из пункта выдачи
купи|купить|куплю|продукты для ужина
позвони|позвонить|позвоню|преподавателю
напиши|написать|напишу|письмо заказчику
забронируй|забронировать|забронирую|номер в гостинице
загрузи|загрузить|загружу|документы в личный кабинет
скачай|скачать|скачаю|архив проекта
принеси|принести|принесу|справку в деканат
закажи|заказать|закажу|билеты на поезд
исправь|исправить|исправлю|ошибку в отчёте
обнови|обновить|обновлю|зависимости приложения
удали|удалить|удалю|тестовую ветку
верни|вернуть|верну|книгу в библиотеку
согласуй|согласовать|согласую|макет с дизайнером
пришли|прислать|пришлю|фотографии с конференции
распечатай|распечатать|распечатаю|заявление на отпуск
собери|собрать|соберу|пакет документов
встреть|встретить|встречу|гостя на вокзале
замени|заменить|заменю|батарейку в датчике
сверь|сверить|сверю|суммы в накладной
перенеси|перенести|перенесу|резервную копию на диск
проведи|провести|проведу|инвентаризацию оборудования
отремонтируй|отремонтировать|отремонтирую|принтер в кабинете
перезагрузи|перезагрузить|перезагружу|тестовый роутер
распакуй|распаковать|распакую|посылку с кабелями
дополни|дополнить|дополню|таблицу расходов
подпиши|подписать|подпишу|акт выполненных работ
переведи|перевести|переведу|инструкцию для клиента
заполни|заполнить|заполню|анкету на сайте
поправь|поправить|поправлю|отступы в документе
переименуй|переименовать|переименую|папку с черновиками
продли|продлить|продлю|хостинг проекта
сохрани|сохранить|сохраню|квитанцию об оплате
поменяй|поменять|поменяю|пароль роутера
выгрузи|выгрузить|выгружу|статистику посещаемости
протестируй|протестировать|протестирую|новую сборку
зашифруй|зашифровать|зашифрую|резервную копию
перепиши|переписать|перепишу|описание вакансии
уточни|уточнить|уточню|адрес доставки
рассчитай|рассчитать|рассчитаю|смету ремонта
отнеси|отнести|отнесу|одежду в химчистку
вызови|вызвать|вызову|мастера для диагностики
доделай|доделать|доделаю|чертёж детали
запиши|записать|запишу|телефон электрика'''
PATTERNS={
'commitment':[(p,'{fut} {obj} {when}') for p in ('','Я ','Точно ','Обещаю, ')],
'request':[(p,'{inf} {obj} {when}?') for p in ('Не мог бы ты ','Сможешь ','Можешь, пожалуйста, ','Не затруднит тебя ')],
'instruction':[(p,'{imp} {obj} {when}') for p in ('','Пожалуйста, ','Будь добр, ','Слушай, ','Блять, ','Пж ')],
'explicit_reminder':[(p,'{inf} {obj} {when}') for p in ('Напомни ','Не забудь ','Блять, не забудь ')],
'uncertain':[(p,'{fut} {obj} {when}') for p in ('Может, ','Если получится, ','Наверное, ','Хз, ','Как-нибудь ','Возможно, ','Не обещаю, но ','Пока не решил, ' )],
'quote':[(p,'«{imp} {obj} {when}»') for p in ('В фильме герой сказал: ','Он написал: ','Цитирую: ','Например, ')],
'sarcasm':[(p,'{fut} {obj} {when}') for p in ('Ага щас, ','Когда рак на горе свистнет, ','После дождичка в четверг, ','В другой жизни ')],
'process':[(p,'{inf} {obj}') for p in ('По инструкции каждый раз надо ','Обычно необходимо ','Постоянно приходится ','Каждое утро нужно ')],
'completed':[(p,'{obj}') for p in ('Всё уже готово: ','Обсуждали вчера: ','Мне нравится: ','Сейчас смотрю на ')],
'peer_promise':[(p,'{fut} {obj} {when}') for p in ('Я ','Обещаю, ','Точно ','После встречи ')],
}
# Separate families are whole discourse patterns, not random rows from one template.
TIMES=['','завтра','завтра в 18:00','через час','через десять минут','в пятницу вечером','до среды','послезавтра в 15:00']
ORDINARY=[
'Снег всё утро сыплет за окном','Сейчас будем обедать','Отдыхайте и не переживайте','Нам бы так когда-нибудь',
'Да пошло оно нахуй','Катись к черту','Отстань уже','Стараемся потихоньку','Ну ты даёшь','Да хоть завтра',
'Фиг знает, ещё подумаю','Посмотрим, что выйдет','Мы всегда так делаем','Работаем без выходных','Уже едем домой',
'Сегодня сервер сам перезагрузился','Надо же, как интересно','Пока не уверен в результате','Спасибо за помощь',
'Привет как дела','Хорошего вечера','Слушай ну это смешно','Погода опять испортилась','Кот спит на клавиатуре',
'Завтра обещают дождь','Вроде получилось нормально','Планы пока обсуждаем','Я боюсь что сломаю сервер',
'Мы кушать сейчас будем','Вот бы нам так повезло','Там пароль каждый раз надо вводить','Да не вопрос, когда-нибудь',
'Как-нибудь разберусь','Я пока подумаю','Она должна отправить документы','Он завтра закончит отчёт']


def digest(v):return hashlib.sha256(v.encode()).hexdigest()
def canonical(t):return re.sub(r'\W+',' ',t.lower().replace('ё','е')).strip()

def main():
 OUT.mkdir(exist_ok=True);rows=[];seen={};conflicts=[]
 def add(family,text,role,label,intent,action='',when='',messages=None,expected_count=None):
  key=(canonical(text),role)
  if key in seen:
   if seen[key]!=label:conflicts.append(family)
   return
  seen[key]=label
  # Whole pattern family stays in one split; holdout never loaded by training.
  split='train' if family.startswith('supplement:') else ('train','train','train','validation','test','holdout')[int(digest(family)[:8],16)%6]
  rows.append({'id':digest(family+'|'+text+'|'+role)[:20],'family':family,'split':split,'text':text,'role':role,
    'label':label,'intent':intent,'assignee':'owner' if label=='positive' else 'none','action':action,
    'temporal_expression':when or None,'context_dependency':bool(messages),'messages':messages or [],
    'expected_decision':'create' if label=='positive' else 'ignore','expected_count':expected_count if expected_count is not None else int(label=='positive')})
 for category,patterns in PATTERNS.items():
  for n,(prefix,pattern) in enumerate(patterns):
   for frame in FRAMES.splitlines():
    imp,inf,fut,obj=frame.split('|')
    for when in TIMES:
     text=prefix+pattern.format(imp=imp,inf=inf,fut=fut,obj=obj,when=when);text=re.sub(r'\s+',' ',text).strip()
     for role in ('owner','peer'):
      positive=(category in ('commitment','peer_promise') and role=='owner' or category in ('request','instruction') and role=='peer' or category=='explicit_reminder' and (prefix.startswith('Напомни') or role=='peer'))
      add(category+':'+str(n),text,role,'positive' if positive else 'negative',category,inf+' '+obj,when)
 for i,text in enumerate(ORDINARY):
  for prefix in ('','Ну, ','Короче, '):
   for role in ('owner','peer'):add('ordinary:'+str(i),prefix+text,role,'negative','conversation')
 # Dialog families store gold independent of the classifier, both author directions.
 for i,frame in enumerate(FRAMES.splitlines()):
  imp,inf,fut,obj=frame.split('|');other=FRAMES.splitlines()[(i+7)%len(FRAMES.splitlines())].split('|')
  for when in TIMES[1:]:
   for variant in range(4):
    text=f'{imp} {obj} {when}; {other[0]} {other[3]}'
    add('multitask:'+str(variant),text+(' пожалуйста' if variant else ''),'peer','positive','multitask',inf+' '+obj,when,expected_count=2)
    messages=[{'role':'peer','text':f'{when} нужно {inf} {obj}'},{'role':'owner','text':['Я возьму на себя','Беру на себя','Я займусь этим','Это на мне'][variant]}, {'role':'peer','text':'Давай к 18:00'},{'role':'owner','text':'Договорились'}]
    add('dialog:'+str(variant),' | '.join(m['text'] for m in messages),'owner','positive','multi_turn',inf+' '+obj,when,messages=messages)
 # ASR-like punctuation/case changes are separate grouped scenarios, not private speech.
 for i,frame in enumerate(FRAMES.splitlines()):
  imp,inf,fut,obj=frame.split('|')
  for when in TIMES:
   for role in ('owner','peer'):
    text=f'э ну {imp} {obj} {when} пожалуйста'.lower()
    add('asr:punctuation',text,role,'positive' if role=='peer' else 'negative','asr',inf+' '+obj,when)
 # Training-only coverage supplement after validation revealed no owner-reminder family in train.
 # Frozen holdout and all its labels remain unchanged and have not been evaluated.
 for frame in FRAMES.splitlines():
  imp,inf,fut,obj=frame.split('|')
  for when in TIMES:
   for role in ('owner','peer'):
    add('supplement:explicit_polite',f'Напомни, пожалуйста, {inf} {obj} {when}'.strip(),role,'positive','explicit_reminder',inf+' '+obj,when)
 assert not conflicts,conflicts
 rows.sort(key=lambda r:r['id']);data=''.join(json.dumps(r,ensure_ascii=False,sort_keys=True)+'\n' for r in rows)
 # An immutable held-out file is written separately from development data.
 dev=''.join(json.dumps(r,ensure_ascii=False,sort_keys=True)+'\n' for r in rows if r['split']!='holdout')
 hold=''.join(json.dumps(r,ensure_ascii=False,sort_keys=True)+'\n' for r in rows if r['split']=='holdout')
 if (OUT/'holdout-v3.jsonl').exists():assert (OUT/'holdout-v3.jsonl').read_text()==hold,'Frozen holdout cannot change'
 (OUT/'dataset-v3.jsonl').write_text(dev);(OUT/'holdout-v3.jsonl').write_text(hold)
 report={'synthetic_only':True,'rows':len(rows),'splits':dict(Counter(r['split'] for r in rows)),
 'labels':dict(Counter(r['label'] for r in rows)),'families':len({r['family'] for r in rows}),
 'category_counts':dict(Counter(r['intent'] for r in rows)),'conflicting_labels':len(conflicts),
 'normalized_duplicates':0,'dataset_sha256':digest(dev),'holdout_sha256':digest(hold),
 'limitations':'Factorized controlled scenarios, not 70k independently authored utterances. Family-disjoint splits; lexical/action frames recur. Not a live-quality estimate. Near-template generalization remains a risk.'}
 (OUT/'dataset-card.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report,indent=2))

if __name__=='__main__':main()
