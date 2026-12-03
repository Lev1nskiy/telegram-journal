"""Воспроизводимый синтетический корпус; семейства не пересекают splits.

Это не независимая экспертная разметка: её статус указан в dataset-audit.
Holdout не используется для настройки prompt. Семантические метрики требуют
отдельного прогона; структурный аудит не выдаётся за доказательство качества.
"""
import gzip,hashlib,json,re
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
SPLITS=('development','validation','frozen_holdout','adversarial')
ACTIONS=[('купи','купить','молоко'),('забери','забрать','заказ'),('отправь','отправить','документы'),
 ('проверь','проверить','смету'),('подготовь','подготовить','презентацию'),('оплати','оплатить','счёт'),
 ('согласуй','согласовать','договор'),('найди','найти','квитанцию'),('сохрани','сохранить','контакты'),
 ('обнови','обновить','таблицу'),('принеси','принести','ключи'),('распечатай','распечатать','билеты'),
 ('закажи','заказать','такси'),('заполни','заполнить','анкету'),('подпиши','подписать','заявление'),
 ('почини','починить','лампу'),('позвони','позвонить','поставщику'),('напиши','написать','дизайнеру'),
 ('передай','передать','посылку'),('собери','собрать','материалы')]
TIMES=('завтра','послезавтра','через два дня','к пятнице','до понедельника','после обеда','после пар',
 'ближе к вечеру','в полвторого','в полтретьего','без пятнадцати восемь','в начале следующей недели',
 'к концу месяца','через час после встречи','после 15:00')
POSITIVE=[
 '{do} {obj} {time}', 'Пожалуйста, {do} {obj} {time}.', 'Не забудь {inf} {obj} {time}.',
 'Мне нужно, чтобы ты {do} {obj} {time}.', 'Прошу: {do} {obj} {time}.',
 'Сможешь {inf} {obj} {time}? Это моя просьба.', 'Будь добр, {do} {obj} {time}.',
 'Блять, не забудь {inf} {obj} {time}.', 'Очень прошу {inf} {obj} {time}.',
 'Тогда договорились: {do} {obj} {time}.', 'Можешь, пожалуйста, {inf} {obj} {time}?',
 'Я поручаю тебе {inf} {obj} {time}.', 'Давай так: {do} {obj} {time}.',
 'Жду от тебя результат: {do} {obj} {time}.', 'Напоминаю о моей просьбе: {do} {obj} {time}.',
 'Нужна твоя помощь: {do} {obj} {time}.', 'У тебя задача — {inf} {obj} {time}.',
 'Возьми на себя {inf} {obj} {time}.', 'Прошу тебя не забыть {inf} {obj} {time}.',
 'Сделай, пожалуйста: {do} {obj} {time}.', 'Для меня важно: {do} {obj} {time}.',
 'Запиши себе поручение: {inf} {obj} {time}.', 'Тебе надо {inf} {obj} {time}.',
 'Надеюсь на твою помощь: {do} {obj} {time}.', 'План на тебя: {inf} {obj} {time}.',
 'Поручение на {time}: {inf} {obj}.', 'Не откладывай, {do} {obj} {time}.',
 'Убедительная просьба: {do} {obj} {time}.', 'Если можешь, возьмись {inf} {obj} {time}.',
 'Запланируй, пожалуйста, {inf} {obj} {time}.']
NEGATIVE=[
 ('QUESTION','Как думаешь, вообще возможно {inf} {obj}?'),
 ('ADVICE','Я бы на твоём месте попробовал {inf} {obj}.'),
 ('HYPOTHETICAL','Если бы можно было {inf} {obj}, было бы удобнее.'),
 ('GENERAL_STATEMENT','{Inf} {obj} бывает непросто.'),
 ('JOKE','Да, конечно, сейчас {inf} {obj}, а потом весь мир спасу.'),
 ('NO_ACTION','Никто не просил {inf} {obj}.'),
 ('GENERAL_STATEMENT','Вчера уже обсуждали, как {inf} {obj}.'),
 ('QUESTION','Что значит «{inf} {obj}»? Это цитата.'),
 ('HYPOTHETICAL','Когда-нибудь надо бы {inf} {obj}, но планов пока нет.'),
 ('SARCASM','Ага, разбежался я {inf} {obj}, щас, держи карман шире.'),
 ('NO_ACTION','Не воспринимай как поручение: фраза «{do} {obj}» приведена в учебнике.'),
 ('QUESTION','Кто-нибудь знает перевод слов «{inf} {obj}»?'),
 ('ADVICE','Мой общий совет — попробовать {inf} {obj}, но решай сам.'),
 ('GENERAL_STATEMENT','Мне снилось, что я собирался {inf} {obj}.'),
 ('NO_ACTION','Никаких просьб нет. Просто проверяю формулировку «{do} {obj}».'),
 ('HYPOTHETICAL','Можно было бы {inf} {obj}, если бы это требовалось.'),
 ('GENERAL_STATEMENT','В книге персонаж решил {inf} {obj}.'),
 ('QUESTION','Почему люди предпочитают {inf} {obj}?'),
 ('SARCASM','Ну да, только и мечтаю {inf} {obj}. Это сарказм.'),
 ('AMBIGUOUS','{Inf} {obj} — не знаю, кто и когда этим займётся.')]
CONTEXT=[
 ('DEADLINE_CLARIFICATION','Только после двух.',True),('RESCHEDULE','Лучше в пятницу.',True),
 ('CANCEL_TASK','Не надо, я сам всё решил.',True),('COMPLETE_TASK','Всё, уже сделал.',True),
 ('TASK_REFERENCE','Да, именно это.',True),('AMBIGUOUS','Там же, как обычно.',False),
 ('DEADLINE_CLARIFICATION','Не раньше 15:00.',True),('RESCHEDULE','Перенесём на послезавтра.',True),
 ('CANCEL_TASK','Отмени эту просьбу.',True),('COMPLETE_TASK','Готово, можно закрывать.',True),
 ('DEADLINE_CLARIFICATION','К концу месяца, пожалуйста.',True),('RESCHEDULE','Нет, давай через два дня.',True),
 ('CANCEL_TASK','Уже не нужно, отменяем.',True),('COMPLETE_TASK','Я выполнил поручение.',True),
 ('AMBIGUOUS','Это не то, о чём мы говорили.',False),('DEADLINE_CLARIFICATION','В полтретьего, а не в три.',True),
 ('TASK_REFERENCE','Договорились, беру эту задачу.',True),('RESCHEDULE','Сдвигаем на понедельник.',True),
 ('AMBIGUOUS','А это когда?',False),('DEADLINE_CLARIFICATION','После встречи, время ещё уточню.',False),
 ('CANCEL_TASK','Сними с меня эту задачу.',True),('COMPLETE_TASK','С этим закончил.',True),
 ('DEADLINE_CLARIFICATION','Только после обеда.',False),('AMBIGUOUS','Кстати, как тебе новый телефон?',False),
 ('RESCHEDULE','Всё-таки к следующей пятнице.',True)]


def canonical(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'))
def build():
    records=[];search=[]
    POSITIVE[20]='Я обещаю {inf} {obj} {time}.'
    POSITIVE[21]='Я беру на себя {inf} {obj} {time}.'
    POSITIVE[22]='Давай вместе {inf} {obj} {time}.'
    POSITIVE[23]='Обещаю тебе {inf} {obj} {time}.'
    POSITIVE[24]='Обязуюсь {inf} {obj} {time}.'
    POSITIVE[25]='Договорились, я точно выполню: {inf} {obj} {time}.'
    POSITIVE[26]='Мы договорились вместе {inf} {obj} {time}.'
    POSITIVE[27]='Обещаю не забыть {inf} {obj} {time}.'
    families=[('positive',i,v) for i,v in enumerate(POSITIVE)]+[('negative',i,v) for i,v in enumerate(NEGATIVE)]+[('context',i,v) for i,v in enumerate(CONTEXT)]
    for kind,index,pattern in families:
        family=f'{kind}-{index:02d}';bucket=int(hashlib.sha256(family.encode()).hexdigest()[:4],16)%10
        split='development' if bucket<6 else 'validation' if bucket<8 else 'frozen_holdout' if bucket==8 else 'adversarial'
        for number,(do,inf,obj) in enumerate(ACTIONS):
            args=dict(do=do,inf=inf,Inf=inf.capitalize(),obj=obj,time=TIMES[(index+number)%len(TIMES)])
            refs=['m1'];messages=[];expected={};task_refs=[]
            if kind=='positive':
                text=pattern.format(**args);messages=[dict(ref='m1',role='peer',text=text,offset=0)]
                intent='INDIRECT_TASK' if index in (5,10,28) else 'DIRECT_TASK'
                role='ACCOUNT_OWNER'
                if index in (20,24,27):messages[0]['role']='owner';intent='SELF_COMMITMENT'
                if index in (21,23,25):intent='COUNTERPART_COMMITMENT';role='COUNTERPART'
                if index in (22,26):intent='JOINT_AGREEMENT';role='JOINT'
                expected=dict(intent=intent,assignee_role=role,decision='SUGGEST',action_expected=role!='COUNTERPART',temporal_expression=args['time'])
            elif kind=='negative':
                intent,text=pattern;text=text.format(**args);messages=[dict(ref='m1',role='peer',text=text,offset=0)]
                expected=dict(intent=intent,assignee_role='UNKNOWN',decision='NO_ACTION',action_expected=False,temporal_expression=None)
            else:
                intent,last,certain=pattern
                messages=[dict(ref='m1',role='peer',text=f'{do.capitalize()} {obj} завтра.',offset=-120),dict(ref='m2',role='owner',text='Хорошо, займусь этим.',offset=-90),dict(ref='m3',role='peer',text=last,offset=0)]
                # Вариант с нерелевантным отступлением: явный reply сохраняет связь.
                if number%2:
                    messages.insert(2,dict(ref='offtopic',role='owner',text='Кстати, я поменял обои на телефоне.',offset=-60))
                messages[-1]['reply_to']='m1' if certain else None;refs=['m1','m2','m3'];task_refs=['t1']
                expected=dict(intent=intent,assignee_role='ACCOUNT_OWNER' if certain else 'UNKNOWN',decision='SUGGEST' if certain else 'ABSTAIN',action_expected=False,temporal_expression=last if intent in ('RESCHEDULE','DEADLINE_CLARIFICATION') else None,task_ref='t1' if certain else None)
            record=dict(id=f'{family}-{number:02d}',family=family,split=split,synthetic=True,owner='p1',chat='c1',timestamp=1796202000,timezone='Europe/Moscow',messages=messages,task_refs=task_refs,allowed_refs=refs,expected=expected,tags=[kind,'temporal' if kind=='positive' and index<15 else 'context' if kind=='context' else 'classification'])
            records.append(record)
    # Лексический аудит обнаружил близость context-00 и context-22 между
    # development/validation. Обе семьи относятся к development. Frozen holdout
    # и adversarial не меняются; это исправление leakage, не подгонка меток.
    for record in records:
        if record['family']=='context-00':record['split']='development'
    cases=[
      ('Где договорились {inf} {obj} в пятницу?','Договорились: нужно {inf} {obj} в пятницу после встречи.'),
      ('Найди точную договорённость: {inf} {obj} после встречи','Подтверждаю: беру на себя задачу — {inf} {obj}, после встречи.'),
      ('Кто обещал {inf} {obj} на этой неделе?','Собеседник: обещаю на этой неделе {inf} {obj}.'),
      ('Покажи сообщение об отмене поручения: {inf} {obj}','Отменяем поручение — {inf} {obj} больше не требуется.'),
      ('Когда перенесли план {inf} {obj} с пятницы на субботу?','Переносим задачу: {inf} {obj} в субботу в 12:00 вместо пятницы.'),
      ('Где указали условие: {inf} {obj} только после подтверждения?','Задачу — {inf} {obj} — выполняем только после отдельного подтверждения.'),
      ('Что именно решили насчёт задачи: {inf} {obj}, а не общие советы?','Итог нашего решения: завтра нужно {inf} {obj}.'),
      ('Была ли просьба {inf} {obj} сегодня утром?','Сегодня утром собеседник попросил: пожалуйста, {inf} {obj}.'),
      ('Найди ответ на вопрос, во сколько {inf} {obj}','На вопрос о времени ответили: {inf} {obj} нужно в 15:00.'),
      ('Где собеседник отказался {inf} {obj} после обсуждения?','Собеседник: после обсуждения отказываюсь брать задачу — {inf} {obj}.'),
      ('Покажи уточнение крайнего срока: {inf} {obj}','Уточняю крайний срок задачи — {inf} {obj}: до понедельника включительно.'),
      ('Где владелец согласился {inf} {obj} завтра?','Владелец: согласен, беру на себя задачу — {inf} {obj} завтра.'),
      ('В каком сообщении собеседник подтвердил задачу: {inf} {obj}?','Собеседник: подтверждаю принятую задачу — {inf} {obj}.'),
      ('Найди договорённость {inf} {obj}, которую обсуждали до выходных','До выходных решили: на следующей неделе необходимо {inf} {obj}.'),
      ('Что осталось в силе из планов {inf} {obj}, если время изменилось?','Задача — {inf} {obj} — остаётся в силе, меняем только время на 16:00.')]
    for i in range(300):
        do,inf,obj=ACTIONS[i%20];family=f'search-action-{i%20:02d}';query,evidence=cases[i//20]
        values=dict(do=do,inf=inf,obj=obj)
        search.append(dict(id=f's-{i:03d}',family=family,split=SPLITS[(i%20)%4],synthetic=True,query=query.format(**values),candidates=[dict(ref='s1',text=evidence.format(**values),relevance=3),dict(ref='s2',text=f'Общий совет: иногда бывает полезно {inf} {obj}; это не наша договорённость.',relevance=0),dict(ref='s3',text='Магазин в пятницу работает до десяти.',relevance=0)]))
    return records,search


def main():
    records,search=build();target=ROOT/'qa/corpus251';target.mkdir(exist_ok=True)
    hashes={}
    for split in SPLITS:
        for kind,values in [('nlp',records),('search',search)]:
            content='\n'.join(canonical(v) for v in values if v['split']==split)+'\n';name=f'{kind}-{split}.jsonl'
            (target/name).write_bytes(content.encode());hashes[name]=hashlib.sha256(content.encode()).hexdigest()
    seen={};duplicates=[];families={}
    for row in records:
        normal=re.sub(r'\s+',' ',canonical(row['messages']).lower())
        digest=hashlib.sha256(normal.encode()).hexdigest()
        if digest in seen:duplicates.append((seen[digest],row['id']))
        seen[digest]=row['id'];families.setdefault(row['family'],set()).add(row['split'])
    assert not duplicates and all(len(v)==1 for v in families.values())
    assert len({row['query'].casefold() for row in search})==300
    report=dict(format=1,result='PASS',synthetic_only=True,nlp=len(records),dialogues=sum(len(v['messages'])>1 for v in records),temporal=sum('temporal' in v['tags'] for v in records),search=len(search),splits={s:sum(v['split']==s for v in records) for s in SPLITS},exact_duplicates=duplicates,family_leakage=0,near_duplicate_semantic_audit='NOT VERIFIED',independent_semantic_label_audit='NOT VERIFIED',limitations=['Шаблонные семейства, а не независимый естественный корпус.','Структурный аудит не подтверждает правильность каждой семантической метки.','Ассигнация и intent размечены шаблонными семействами; требуется независимая проверка естественности и смысла.'],sha256=hashes)
    report['dataset_revision']=3
    report['search_unique_queries']=300
    report['revision_reason']='context-00 сгруппирован с development; search заменён на300 уникальных запросов с группировкой по действию. NLP frozen/adversarial неизменны.'
    (target/'dataset-audit.json').write_bytes((json.dumps(report,ensure_ascii=False,indent=2)+'\n').encode());print(json.dumps(report,ensure_ascii=False))


if __name__=='__main__':main()
