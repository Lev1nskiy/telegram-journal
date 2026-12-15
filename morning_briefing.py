"""Ежедневная сводка из действующего Task Manager, без зависимости от LLM."""
from datetime import datetime,timedelta,time as wall_time
from html import escape
import re
import os
import time
from zoneinfo import ZoneInfo,ZoneInfoNotFoundError

WISHES=(
 'Пусть сегодня всё получится.', 'Желаю продуктивного и спокойного дня.',
 'Самое время взглянуть на планы на сегодня.', 'Пусть задачи решаются легко.',
 'Надеюсь, найдётся время и для дел, и для себя.', 'Вот что осталось в твоих планах.',
 'Пусть день начнётся приятно и пройдёт без суеты.', 'Желаю ясных мыслей и хорошего настроения.',
 'Начнём с самого важного и оставим время на отдых.', 'Пусть всё нужное окажется под рукой.',
 'Желаю удачных встреч и простых решений.', 'Новый день — ещё один шаг к твоим планам.',
 'Пусть сегодня будет больше приятных новостей.', 'Желаю сил на важное и спокойствия в мелочах.',
 'Пусть планы складываются без лишней спешки.', 'Хорошего тебе дня и удобного ритма.',
 'Начнём день с понятного списка дел.', 'Пусть сегодняшний день порадует тебя.',
 'Желаю лёгкого старта и приятного вечера.', 'Пусть рядом будут люди, с которыми легко.',
 'Пусть на каждую задачу найдётся своё время.', 'Желаю интересных идей и уверенных решений.',
 'Пусть важные дела продвинутся вперёд.', 'Хорошего дня, в котором есть место для паузы.',
 'Пусть утро задаст приятный темп.', 'Желаю спокойной работы и заслуженного отдыха.',
 'Пусть сегодня станет немного проще то, что откладывалось.', 'Желаю хорошего настроения с самого утра.',
 'Давай посмотрим, что важно не потерять из виду.', 'Пусть заботы останутся посильными.',
 'Желаю удачного дня без ненужных хлопот.', 'Пусть у тебя получится сделать главное.',
 'Новый день уже начался — вот твои ориентиры.', 'Пусть найдётся время на маленькие радости.',
 'Желаю удобного расписания и ясных приоритетов.', 'Пусть нужные ответы приходят вовремя.',
 'Хорошего дня и приятных результатов.', 'Пусть дела идут своим чередом, без лишней тревоги.',
 'Желаю ровного темпа и хороших встреч.', 'Пусть сегодня будет повод собой порадоваться.')
WEEKDAYS=('Понедельник','Вторник','Среда','Четверг','Пятница','Суббота','Воскресенье')
MONTHS=('января','февраля','марта','апреля','мая','июня','июля','августа','сентября','октября','ноября','декабря')


def effective_due(item):
    # Reminder уже мог сработать и очистить due; календарный срок остаётся
    # в temporal. Это только отображение, не повод повторять напоминание.
    value=item.get('due') or (item.get('temporal') or {}).get('due')
    return value if isinstance(value,(int,float)) and not isinstance(value,bool) else None


def safe_text(text,budget=220):
    parts=[];used=0
    for char in str(text):
        piece=escape(char);size=len(piece.encode('utf-16-le'))//2
        if used+size>budget:return ''.join(parts)+'…'
        parts.append(piece);used+=size
    return ''.join(parts)


class MorningBriefing:
    def __init__(self,store):
        self.store=store
        store.db.executescript('''CREATE TABLE IF NOT EXISTS jmb_daily(
          identity BLOB PRIMARY KEY,local_date TEXT NOT NULL,state TEXT NOT NULL,
          job INTEGER,deadline REAL NOT NULL,revision INTEGER NOT NULL,expires REAL NOT NULL);
          CREATE INDEX IF NOT EXISTS jmb_daily_job ON jmb_daily(job);
          CREATE TRIGGER IF NOT EXISTS jmb_job_removed AFTER DELETE ON queue BEGIN
          UPDATE jmb_daily SET job=NULL,state=CASE WHEN state='QUEUED' THEN 'DISCARDED' ELSE state END WHERE job=OLD.id;END;''')

    def settings(self,owner):
        if self.store.get('owner')!=owner:raise ValueError('BRIEFING_OWNER_MISMATCH')
        value=self.store.get('briefing_settings',owner)
        if value is None:
            value=dict(enabled=True,time='07:00',timezone='Europe/Moscow',days=list(range(7)),send_empty=True,late_minutes=180,revision=1)
            self.store.put(value,'briefing_settings',owner)
        return value

    def update(self,owner,**changes):
        value=self.settings(owner).copy()
        if set(changes)-{'enabled','time','timezone','days','send_empty','late_minutes'}:raise ValueError('Неподдерживаемая настройка')
        value.update(changes)
        if type(value['enabled']) is not bool or type(value['send_empty']) is not bool:raise ValueError('Нужен переключатель')
        if not isinstance(value['time'],str) or not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d',value['time']):raise ValueError('Время: ЧЧ:ММ, например 07:00')
        if not isinstance(value['timezone'],str) or len(value['timezone'])>64:raise ValueError('Укажи IANA timezone, например Europe/Moscow')
        try:ZoneInfo(value['timezone'])
        except (ValueError,ZoneInfoNotFoundError):raise ValueError('Неизвестный часовой пояс') from None
        if not isinstance(value['days'],list) or len(set(value['days']))!=len(value['days']) or any(type(v) is not int or not 0<=v<=6 for v in value['days']):raise ValueError('Дни: числа от 1 до 7')
        if type(value['late_minutes']) is not int or not 5<=value['late_minutes']<=360:raise ValueError('Поздняя доставка: от 5 до 360 минут')
        value['revision']+=1
        with self.store.db:
            self.store.put(value,'briefing_settings',owner)
            self.store.forget('briefing_next',owner)
        return value

    @staticmethod
    def slot(now,settings):
        local=datetime.fromtimestamp(now,ZoneInfo(settings['timezone']));hour,minute=map(int,settings['time'].split(':'))
        intended=local.replace(hour=hour,minute=minute,second=0,microsecond=0,fold=0)
        # Для несуществующего DST-времени используем первую корректную
        # round-trip дату; повторный осенний час защищён local_date key.
        scheduled=datetime.fromtimestamp(intended.timestamp(),local.tzinfo)
        midnight=datetime.combine(local.date()+timedelta(days=1),wall_time(),local.tzinfo).timestamp()
        # Окно принадлежит одной локальной дате: вчерашние сводки не догоняем.
        return local,scheduled.timestamp(),min(midnight,scheduled.timestamp()+settings['late_minutes']*60)

    @classmethod
    def next_slot(cls,now,settings):
        local=datetime.fromtimestamp(now,ZoneInfo(settings['timezone']))
        for days in range(8):
            date=local.date()+timedelta(days=days)
            probe=datetime.combine(date,wall_time(12),local.tzinfo).timestamp()
            candidate,start,_=cls.slot(probe,settings)
            if candidate.weekday() in settings['days'] and start>now:return start
        return None

    def daily_key(self,owner,date):return self.store.index(('morning_briefing',owner,date))

    def items(self,owner,now):
        memory=self.store.memory
        # Расшифровываем потоково, доступ проверяется при каждом открытии.
        rows=self.store.db.execute('SELECT data FROM jm_tasks WHERE active=1 AND deadline>? ORDER BY deadline,identity',(now,))
        partial=False;items=[]
        for (blob,) in rows:
            item=self.store.unpack(blob)
            if (item.get('owner')==owner and item.get('status') in ('PENDING','SCHEDULED','ACTIVE','CONFIRMED','RESCHEDULED','WAITING')
                and item.get('deadline',0)>now and memory.active(owner,item) and self.store.archive.access.allowed(owner,item['chat'])):items.append(item)
        return items,partial

    def links(self,owner,date,preview=False):
        from journal_renderer import button
        cache=None if preview else self.store.get('briefing_links',owner,date)
        ui=self.store.ui
        if not cache or not self.store.get('ui_card',owner,cache['tasks']) or not self.store.get('ui_card',owner,cache['settings']):
            tasks,t=ui.new(owner,'tasks',view='all');settings,s=ui.new(owner,'briefing')
            cache=dict(tasks=tasks,settings=settings)
            if not preview:self.store.put(cache,'briefing_links',owner,date,expires_at=int(time.time())+86400)
        tasks=self.store.get('ui_card',owner,cache['tasks']);settings=self.store.get('ui_card',owner,cache['settings'])
        if not tasks or not settings:return []
        return [[button('📋 Все задачи',ui.cb(cache['tasks'],tasks,'view.all'))],
                [button('📌 На сегодня',ui.cb(cache['tasks'],tasks,'view.today')),button('🔴 Просроченные',ui.cb(cache['tasks'],tasks,'view.overdue'))],
                [button('⚙️ Настройки сводки',ui.cb(cache['settings'],settings,'brief.open'))]]

    def render(self,owner,now=None,preview=False,*,page=0,nav=None,consume=False):
        from journal_renderer import Card
        now=time.time() if now is None else now;settings=self.settings(owner);local,_,_=self.slot(now,settings)
        items,partial=self.items(owner,now);name=self.store.get('briefing_name',owner) or ''
        name=''.join(v for v in str(name) if v.isprintable())[:50]
        from morning_wishes import choose,wish
        if not items and not settings['send_empty'] and not preview:return None
        greeting=wish(choose(self.store,owner,local.date().isoformat(),consume))
        lines=['<b>☀️ Доброе утро'+(', '+escape(name) if name else '')+'!</b>',escape(greeting),
               f'\n📅 {WEEKDAYS[local.weekday()]}, {local.day} {MONTHS[local.month-1]}']
        if preview:lines.insert(0,'<i>Предпросмотр — расписание не изменено.</i>')
        if not items:
            if not settings['send_empty'] and not preview and not partial:return None
            lines.append('\nВ проверенной части нет доступных задач. Полный список — в Task Manager.' if partial else '\nНа данный момент у тебя нет невыполненных задач. Можно спокойно начинать день!')
        else:
            lines.append(f'\nВ сводке открытых задач: {len(items)}.' if partial else f'\nУ тебя осталось {len(items)} открытых задач.')
            groups={k:[] for k in ('OVERDUE','TODAY','UPCOMING','NO_DEADLINE','WAITING')}
            for item in items:
                due=effective_due(item)
                day=datetime.fromtimestamp(due,local.tzinfo).date() if due is not None else None
                key=('WAITING' if item.get('assignee') in ('peer','counterpart') or item['status']=='WAITING' else
                     'OVERDUE' if due is not None and due<now else 'TODAY' if day==local.date() else 'UPCOMING' if due is not None else 'NO_DEADLINE')
                groups[key].append(item)
            page=min(max(0,page),(len(items)-1)//12)
            offset=page*12
            shown=0
            skipped=0
            for key,title in [('OVERDUE','🔴 Просроченные'),('TODAY','📌 На сегодня'),('UPCOMING','📆 Предстоящие'),('NO_DEADLINE','📝 Без срока'),('WAITING','⌛ Ожидаем от собеседников')]:
                values=groups[key]
                if not values:continue
                if skipped+len(values)<=offset:
                    skipped+=len(values)
                    continue
                lines.append(f'\n<b>{title} — {len(values)}</b>')
                for item in sorted(values,key=lambda i:(effective_due(i) or float('inf'),i.get('created_at',0),i['id'])):
                    if skipped<offset:
                        skipped+=1
                        continue
                    if shown>=12:break
                    due=effective_due(item);prefix=''
                    if due is not None:
                        stamp=datetime.fromtimestamp(due,local.tzinfo);prefix=stamp.strftime('%H:%M') if stamp.date()==local.date() else f'{stamp.day} {MONTHS[stamp.month-1]} · '+stamp.strftime('%H:%M')
                    text=('🔔 ' if item.get('due') else '')+str(item['body']);text=text[:118]+'…' if len(text)>118 else text
                    lines.append('• '+safe_text((prefix+' — ' if prefix else '')+text));shown+=1
                if shown>=12:break
            if len(items)>offset+shown:lines.append(f'\nИ ещё {len(items)-offset-shown} открытых задач. Полный список — по кнопке ниже.')
        keys=self.links(owner,local.date().isoformat(),preview)
        if len(items)>12:
            from journal_renderer import button
            if nav is None:
                token,state=self.store.ui.new(owner,'digest')
                nav=lambda action:self.store.ui.cb(token,state,action)
            row=[]
            if page:row.append(button('← Ранее',nav('digest.'+str(page-1))))
            if len(items)>offset+shown:row.append(button('Дальше →',nav('digest.'+str(page+1))))
            keys.insert(0,row)
            lines.append(f'Страница {page+1} из {(len(items)+11)//12}')
        return Card('\n'.join(lines),keys)

    def schedule(self,owner,now=None):
        if os.environ.get('JOURNAL_MORNING_BRIEFING','1')=='0':return
        now=time.time() if now is None else now;settings=self.settings(owner);local,start,end=self.slot(now,settings)
        day=local.date().isoformat();key=self.daily_key(owner,day)
        with self.store.db:
            # Никакого повторения неопределённой отправки. По истечении окна
            # удаляется только внутренний job без текстов задач, receipt остаётся.
            stale=self.store.db.execute("SELECT identity,job,state FROM jmb_daily WHERE job IS NOT NULL AND deadline<=?",(now,)).fetchall()
            for identity,job,state in stale:
                ledger=self.store.db.execute('SELECT state FROM jr_sends WHERE id=?',(job,)).fetchone() if self.store.db.execute("SELECT 1 FROM sqlite_master WHERE name='jr_sends'").fetchone() else None
                self.store.db.execute('UPDATE jmb_daily SET state=? WHERE identity=?',('UNKNOWN' if ledger and ledger[0] in ('SENDING','UNKNOWN') else 'EXPIRED',identity))
                self.store.db.execute('DELETE FROM queue WHERE id=?',(job,))
            self.store.db.execute('DELETE FROM jmb_daily WHERE expires<=?',(now,))
            self.store.put(self.next_slot(now,settings) if settings['enabled'] else None,'briefing_next',owner,expires_at=int(now)+8*86400)
            if not settings['enabled'] or local.weekday() not in settings['days'] or now<start:return
            if now>=end or self.store.db.execute('SELECT 1 FROM jmb_daily WHERE identity=?',(key,)).fetchone():return
            if self.store.db.execute('SELECT count(*) FROM queue').fetchone()[0]>=500:return
            if not settings['send_empty'] and self.items(owner,now)==([],False):
                self.store.db.execute("INSERT INTO jmb_daily VALUES (?,?,'SKIPPED_EMPTY',NULL,?,?,?)",(key,day,end,settings['revision'],now+35*86400));return
            marker=dict(date=day,revision=settings['revision'],expires=end)
            self.store.send('sendMessage',chat_id=owner,text='',_morning_briefing=marker)
            job=self.store.db.execute('SELECT max(id) FROM queue').fetchone()[0]
            self.store.db.execute("INSERT INTO jmb_daily VALUES (?,?,'QUEUED',?,?,?,?)",(key,day,job,end,settings['revision'],now+35*86400))
            self.store.db.execute('INSERT OR REPLACE INTO jr_priority VALUES (?,40,?)',(job,now))

    def valid(self,owner,marker,now=None):
        now=time.time() if now is None else now;settings=self.settings(owner);local,start,end=self.slot(now,settings)
        return bool(os.environ.get('JOURNAL_MORNING_BRIEFING','1')!='0' and settings['enabled'] and settings['revision']==marker.get('revision') and local.date().isoformat()==marker.get('date') and local.weekday() in settings['days'] and start<=now<min(end,marker.get('expires',0)))

    def build(self,owner,marker):
        if not self.valid(owner,marker):return None
        card=self.render(owner,consume=True)
        if not card:return None
        return 'sendMessage',dict(chat_id=owner,text=card.text,parse_mode='HTML',reply_markup={'inline_keyboard':card.keyboard},link_preview_options={'is_disabled':True}),None

    def finish(self,job,error,claimed):
        state=('UNKNOWN' if error is not None and error.category in ('timeout','network','invalid_response') else
               'QUEUED' if error is not None and (error.code==429 or error.code>=500) else
               'REJECTED' if error is not None else 'SENT' if claimed else 'CANCELLED')
        self.store.db.execute('UPDATE jmb_daily SET state=? WHERE job=?',(state,job))

    def settings_card(self,owner,callback):
        from journal_renderer import Card,button
        s=self.settings(owner);b=lambda text,action:button(text,callback('brief.'+action))
        days=', '.join(WEEKDAYS[n][:2] for n in s['days']) or 'нет выбранных дней'
        return Card('<b>☀️ Утренняя сводка</b>\n'+('Включена' if s['enabled'] else 'Выключена')+f"\nВремя: {s['time']}\nЧасовой пояс: "+escape(s['timezone'])+f"\nДни: {days}\nОтправлять без задач: "+('Да' if s['send_empty'] else 'Нет')+f"\nПоздняя доставка: {s['late_minutes']} мин.",
          [[b('🔔 Включить / выключить','toggle')],[b('🕖 Изменить время','time'),b('🌍 Часовой пояс','timezone')],
           [b('📅 Дни отправки','days'),b('📝 Отправлять без задач','empty')],[b('Окно поздней доставки','late')],
           [b('👁 Предпросмотр','preview')],[button('← Назад',callback('nav.settings'))]])

    def action(self,owner,action,state,token):
        key=action.removeprefix('brief.');s=self.settings(owner)
        if key=='toggle':self.update(owner,enabled=not s['enabled'])
        elif key=='empty':self.update(owner,send_empty=not s['send_empty'])
        elif key=='preview':
            card=self.render(owner,preview=True)
            self.store.send('sendMessage',chat_id=owner,text=card.text,parse_mode='HTML',reply_markup={'inline_keyboard':card.keyboard})
        elif key in ('time','timezone','days','late'):
            self.store.put({'token':token,'field':'briefing.'+key},'ui_input',owner,expires_at=min(state['expires'],int(time.time())+300))
            prompts={'time':'Введи время ЧЧ:ММ, например 07:00.','timezone':'Напиши Москва, Берлин, Лондон, UTC или название часового пояса, например Europe/Moscow.',
                     'days':'Введи дни от 1 до 7 через запятую: 1 — понедельник, 7 — воскресенье. Например 1,2,3,4,5.',
                     'late':'Введи окно поздней доставки в минутах: от 5 до 360.'}
            self.store.say(owner,prompts[key]+' /cancel — отмена.')
        elif key!='open':return 'Настройка недоступна.'
        state['kind']='briefing';state.pop('chat',None)
        return 'Готово.'

    def input(self,owner,field,text):
        if text=='/cancel':return
        key=field.removeprefix('briefing.');value=text.strip()
        if key=='timezone':value={'москва':'Europe/Moscow','берлин':'Europe/Berlin','лондон':'Europe/London','utc':'UTC'}.get(value.lower(),value)
        if key=='days':
            if not re.fullmatch(r'[1-7](?:\s*,\s*[1-7])*',value):raise ValueError('Дни: числа 1–7 через запятую')
            value=sorted(set(int(v)-1 for v in value.split(',')))
        if key=='late':
            if not value.isdecimal():raise ValueError('Нужно целое число минут')
            key='late_minutes';value=int(value)
        self.update(owner,**{key:value})
