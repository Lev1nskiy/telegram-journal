"""Нативный Deep Search UI: сессии профиля, фильтры и повторная авторизация."""
from dataclasses import asdict
from datetime import datetime,timedelta
from html import escape
import re
import secrets
import sqlite3
import time
from zoneinfo import ZoneInfo
from cryptography.fernet import InvalidToken

from archive_search import ArchiveSearch,SESSION_SECONDS,PAGE_SIZE,excerpt
from contact_directory import CONTACT_PREFIX
from journal_renderer import Card,button,clock,quote
from journal_icons import heading,service_label
from search_contracts import SearchQuery,SearchFilters,parse_query
from search_index import SearchIndexManager
from search_model import default_encoder
from search_providers import HybridSearchProvider,matches

MODES={'hybrid':'Гибридный','semantic':'По смыслу','exact':'Точный'}
TYPES={'text':'Текст','photo':'Фото','video':'Видео','voice':'Голосовые','video_note':'Кружки','document':'Документы','audio':'Аудио','animation':'GIF','sticker':'Стикеры'}


class DeepSearch(ArchiveSearch):
    deep=True
    def __init__(self,store,notify,format_time,*,encoder=None,**kwargs):
        super().__init__(store,notify,format_time,**kwargs)
        self.index=SearchIndexManager(store,encoder or default_encoder())

    def zone(self,owner):
        return self.store.memory.zone(owner) if self.store.memory else 'Europe/Moscow'

    def new(self,owner):
        token=secrets.token_hex(6)
        return token,dict(owner=owner,revision=0,expires=int(time.time())+SESSION_SECONDS,
                          query='',mode=self.store.get('ds_mode',owner) or 'hybrid',filters=asdict(SearchFilters()),
                          results=[],page=0,view='home',message=None,status={})

    def open(self,owner,*,message=None,await_query=False,chat=None):
        token,state=self.new(owner)
        if chat is not None:
            if not self.archive.access.directory.choose(owner,chat):return None
            state['filters']['chat']=chat
        state['message']=message
        state['input_hint']=await_query
        self.store.forget('ui_input',owner)
        if await_query:
            self.store.put({'token':token,'field':'query'},'ds_input',owner,expires_at=state['expires'])
        self.send(token,state)
        return token

    def open_picker(self,owner,*,target='search',message=None):
        if self.store.get('owner')!=owner:return None
        token,state=self.new(owner)
        state.update(view='chats',contact_target=target,message=message)
        self.store.forget('ds_input',owner)
        self.store.forget('ui_input',owner)
        self.send(token,state)
        return token

    def open_source(self,owner,version,*,chat,message=None,context=False):
        if not self.archive.access.allowed(owner,chat):return False
        source=self.index.read_source(version)
        if not source or source['chat']!=chat:return False
        token,state=self.new(owner)
        reference=dict(version=version,digest=source['digest'],reason='Архивный источник')
        state['filters'].update(chat=chat,versions='all')
        state.update(message=message,status={'state':'READY'},view='detail',results=[reference],
                     selected=reference,detail_mode='context' if context else 'source')
        self.send(token,state)
        return True

    def contact_query(self,state,text):
        combined=CONTACT_PREFIX.fullmatch(text)
        if not combined:return False
        person,query=combined.groups()
        if len(query)>400:raise ValueError('QUERY_TOO_LONG')
        state.update(view='chats',contact_query=person,contact_mode='all',contact_page=0,
                     contact_pending_query=query)
        return True

    def save(self,token,state):
        self.store.put(state,'ds_session',state['owner'],token,expires_at=state['expires'])
        self.store.put(token,'ds_active',state['owner'],expires_at=state['expires'])
        # Общий предел зашифрованных UI-сессий применим и к поиску.
        if getattr(self.store,'ui',None):
            self.store.db.execute('INSERT OR IGNORE INTO ju_sessions VALUES (?)',
                                 (self.store.index(('ds_session',state['owner'],token)),))

    def valid(self,owner,token):
        if self.store.get('owner')!=owner:
            return None
        try:state=self.store.get('ds_session',owner,token)
        except (ValueError,TypeError,InvalidToken):return None
        return state if state and state['owner']==owner and state['expires']>time.time() else None

    def request(self,state):
        return SearchQuery(state['owner'],state['query'],state['mode'],SearchFilters(**state['filters']),requested_at=time.time())

    @staticmethod
    def query_signature(state):
        import json
        return (state['owner'],state['query'],state['mode'],json.dumps(state['filters'],sort_keys=True))

    def run_query(self,state):
        if getattr(self,'runtime_defer_queries',False):
            prepared=getattr(self,'runtime_prepared_query',None)
            if prepared is None or self.query_signature(prepared)!=self.query_signature(state):
                from runtime_safety import SearchQueryDeferred
                raise SearchQueryDeferred(state)
            # Источники ещё раз проверяются render/visible и перед отправкой.
            state.update(results=prepared['results'],page=0,view='results',status=prepared['status'])
            return
        provider=HybridSearchProvider(self.index)
        query=self.request(state)
        results=provider.search(query)
        snapshot=[]
        for result in results:
            source=self.index.read_source(result.source_version)
            if source and matches(source,query):
                snapshot.append(dict(version=result.source_version,digest=source['digest'],reason=result.match_reason))
        state.update(results=snapshot,page=0,view='results',status=provider.status)

    def visible(self,state):
        query=self.request(state)
        result=[]
        for reference in state.get('results',[]):
            source=self.index.read_source(reference['version'])
            if source and source['digest']==reference['digest'] and matches(source,query):
                result.append((reference,source))
        return result

    def callback_data(self,token,state,action):
        return f"ds:{token}:{state['revision']}:{action}"

    def render(self,token,state):
        if state['view'] in ('results','detail','search_settings'):
            from deep_search_ui import render
            return render(self,token,state)
        return self.render_legacy(token,state)

    def render_legacy(self,token,state):
        owner=state['owner'];zone=self.zone(owner);refs=[]
        cb=lambda action:self.callback_data(token,state,action)
        b=lambda label,action:button(label,cb(action))
        view=state['view'];filters=state['filters']
        common=[[b(service_label('deep_search','Гибридный'),'mode.hybrid'),b(service_label('memory','По смыслу'),'mode.semantic')],
                [b(service_label('exact','Точный'),'mode.exact')],
                [b(service_label('calendar','Период'),'period'),b(service_label('contacts','Диалог'),'chats')],
                [b(service_label('filter','Тип и фильтры'),'filters'),b('Ввести запрос','input')],
                [b('Задачи','nav.tasks'),b('Настройки','nav.settings')],
                [b('Файлы','nav.files')]]
        if view=='home':
            info=self.index.diagnostics(owner)
            text=heading('search','Deep Search')+'\nНайди сообщение, файл или голосовое.\nРежим: '+MODES[state['mode']]
            if state.get('input_hint'):text+='\nОтправьте поисковую фразу до 200 символов. /cancel — отмена.'
            if info['state']!='READY':text+='\nСмысловой индекс: '+info['state']+'. Поиск по словам доступен.'
            return Card(text,common+[[b('Состояние индекса','status'),b('Завершить','stop')]]),refs
        if view=='filters':
            keys=[[b(('✓ ' if filters['media']==kind else '')+label,'type.'+kind)] for kind,label in TYPES.items()]
            keys += [[b(('✓ ' if filters[key] else '')+label,'toggle.'+key)] for key,label in
                     (('links','Со ссылками'),('edited','Отредактированные'),('transcript','С расшифровкой'))]
            keys += [[b('Входящие','direction.incoming'),b('Исходящие','direction.outgoing')],
                     [b('Все версии' if filters['versions']=='latest' else 'Только последние','versions')],
                     [b('Вложение доступно','attachment.stored'),b('Недоступно','attachment.unavailable')],
                     [b('Сбросить фильтры','reset'),b('К результатам','results')]]
            return Card('<b>Фильтры поиска</b>\nФильтры комбинируются. Повторное нажатие снимает выбранный фильтр.',keys),refs
        if view=='period':
            return Card('<b>Период сообщений</b>\nЧасовой пояс: '+escape(zone),
                [[b('Сегодня','period.today'),b('Вчера','period.yesterday')],
                 [b('Прошлая неделя','period.week'),b('Последние 3 дня','period.days3')],
                 [b('Указать даты','period.input'),b('Без периода','period.clear')],
                 [b('Назад','results')]]),refs
        if view=='chats':
            query=state.get('contact_query','');mode=state.get('contact_mode','recent')
            choices=self.archive.access.directory.find(owner,query,mode=mode)
            limit=12;last=max(0,(len(choices)-1)//limit)
            page=min(last,max(0,state.get('contact_page',0)));state['contact_page']=page
            scoped=choices[page*limit:(page+1)*limit]
            state['chat_choices']=[entry.chat for entry in scoped]
            keys=[]
            for offset,entry in enumerate(scoped):
                label=entry.label(query)
                if sum(other.label(query)==label for other in scoped)>1:
                    label+=f' · {page*limit+offset+1}'
                keys.append([b(('✓ ' if filters['chat']==entry.chat else '')+label,'chat.'+str(offset))])
            nav=[]
            if page:nav.append(b('← Назад','directory.prev'))
            if page<last:nav.append(b('Далее →','directory.next'))
            if nav:keys.append(nav)
            keys.extend([[b('Найти по имени или @тегу','directory.input')],
                         [b('Недавние','directory.recent'),b('Избранные','directory.favorite')],
                         [b('Последний','directory.last'),b('Весь список','directory.all')]])
            target=state.get('contact_target','search')
            if filters['chat'] in state['chat_choices'] and target=='search':
                keys.append([b('Избранное ★','directory.star'),b('Псевдоним','directory.alias')])
            if target not in ('archive_export','archive_export_csv'):
                keys.append([b('Все диалоги','chat.all'),b('Назад','results')])
            else:keys.append([b('Закрыть','stop')])
            text=heading('contacts','Выбрать диалог')
            if query:text+='\nПоиск контакта: '+escape(query)
            if not choices:text+='\nПодходящих доступных диалогов нет.'
            if last:text+=f'\nСтраница {page+1}/{last+1}'
            return Card(text,keys),refs
        if view=='status':
            info=self.index.diagnostics(owner)
            text=f"<b>🧠 Deep Search V2</b>\nСостояние: {info['state']}\nМодель: {escape(info.get('model','—'))}\nЛексический поиск: доступен\nОбработано версий: {info.get('indexed',0)}\nВ очереди: {info.get('pending',0)}\nОшибки: {info.get('failed',0)}\nВерсия индекса: {info.get('version',1)}"
            return Card(text,[[b('Обновить','status'),b('Перестроить индекс','rebuild')],[b('Назад','results')]]),refs
        if view=='rebuild':
            return Card('Перестроить производный индекс? Архив, задачи, ключи и настройки сохранятся; поиск по словам продолжит работать.',
                        [[b('Перестроить','rebuild.yes'),b('Отмена','status')]]),refs
        if view=='detail':
            reference=state.get('selected') or {}
            source=self.index.read_source(reference.get('version',0))
            if not source or source['digest']!=reference.get('digest'):
                return Card('Источник изменился или недоступен.',[[b('Назад','results')]]),refs
            refs.append(source)
            data=source['data'];variant=state.get('detail_mode','source')
            lines=['<b>Архивный источник</b>',escape(self.archive.author(data)),clock(data['sent_at'],zone),
                   'Сообщение удалено в Telegram; разрешённая архивная копия сохранена.' if source['deleted'] else 'Архивная копия доступна.']
            if variant=='context':
                rows=self.store.db.execute('''SELECT latest FROM ja_messages WHERE scope=? AND retain_until>?
                    AND sent_sort BETWEEN ? AND ? ORDER BY ABS(sent_sort-?),id LIMIT 3''',
                    (bytes.fromhex(source['scope']),time.time(),data['sent_at']-3600,data['sent_at']+3600,data['sent_at'])).fetchall()
                for (version,) in rows:
                    item=self.index.read_source(version)
                    if item and item['chat']==source['chat']:
                        refs.append(item);lines += [clock(item['data']['sent_at'],zone),quote(escape(excerpt(item['data'].get('message_text') or item['transcript'] or '',[]))) ]
            elif variant=='transcript':
                lines.append(quote(escape((source['transcript'] or 'Разрешённой расшифровки нет.')[:2200])))
            elif variant=='history':
                rows=self.store.db.execute('SELECT id FROM ja_versions WHERE msg=? ORDER BY id DESC LIMIT 10',(source['ident'],)).fetchall()
                for (version,) in rows:
                    item=self.index.read_source(version)
                    if item:
                        refs.append(item);lines += [clock(item['data'].get('edited_at') or item['data']['sent_at'],zone),quote(escape(excerpt(item['data'].get('message_text') or '',[])[:180]))]
            else:
                lines.append(quote(escape(excerpt(data.get('message_text') or data.get('file_name') or source['transcript'] or '',[]))))
                lines.append('Прямая ссылка Telegram для этого личного сообщения недоступна.')
            keys=[[b('Контекст','detail.context'),b('История','detail.history')]]
            if source['transcript']:keys.append([b('Расшифровка','detail.transcript')])
            if source['availability']=='stored' and data.get('media_type'):keys.append([b('Открыть вложение','download')])
            elif data.get('media_type') and source['availability'] != 'restricted':
                lines.append(escape(self.archive.content(dict(data, message_text='', content_availability=source['availability']))))
            keys.append([b('К результатам','results')])
            return Card('\n'.join(lines),keys),refs
        visible=self.visible(state)
        state['page']=max(0,min(state['page'],max(0,(len(visible)-1)//PAGE_SIZE)))
        start=state['page']*PAGE_SIZE;page=visible[start:start+PAGE_SIZE]
        lines=['<b>🔍 Результаты поиска</b>','Запрос: '+escape(state['query']),'Режим: '+MODES[state['mode']],
               f'Найдено: {len(visible)} в обработанной области.']
        active=[key for key,value in filters.items() if value not in (None,False,'all')]
        if active:lines.append('Фильтры применены; изменить их можно ниже.')
        keys=[]
        for position,(reference,source) in enumerate(page,start):
            refs.append(source);data=source['data']
            lines += ['\n'+escape(self.archive.author(data))+' · '+clock(data['sent_at'],zone),
                      quote(escape(excerpt(data.get('message_text') or source['transcript'] or data.get('file_name') or '',[]))),
                      escape(reference['reason'])+(' · предыдущая версия' if source['version']!=source['latest'] else '')]
            keys.append([b('Контекст','open.'+str(position)),b('Источник','source.'+str(position))])
        if not page:lines.append('Доступных совпадений нет.')
        status=state.get('status') or {}
        if status.get('state')!='READY':lines.append('Индекс: '+status.get('state','PARTIAL')+'. Результаты могут охватывать часть архива.')
        if status.get('lexical_window_partial'):lines.append('Поиск по словам проверил окно до 1500 версий. Для продолжения доступен /search --exact запрос в прежнем режиме.')
        nav=[]
        if start:nav.append(b('Назад','prev'))
        if start+PAGE_SIZE<len(visible):nav.append(b('Далее','next'))
        if nav:keys.append(nav)
        keys += common+[[b('Новый запрос','input'),b('Завершить','stop')]]
        return Card('\n'.join(lines),keys),refs

    def delivery_valid(self,owner,marker):
        state=self.valid(owner,marker.get('token'))
        return bool(state and state['revision']==marker.get('revision'))

    def claim_fallback(self,owner,marker):
        state=self.valid(owner,marker.get('token'))
        if not state or state['revision']!=marker.get('revision') or state.get('fallback_used'):return False
        state['fallback_used']=True
        self.save(marker['token'],state)
        return True

    def delivered(self,owner,marker,result):
        state=self.valid(owner,marker.get('token'))
        mid=result.get('message_id') if isinstance(result,dict) else None
        if state and state['revision']==marker.get('revision') and type(mid) is int and mid>0:
            state['message']=mid
            self.save(marker['token'],state)

    def send(self,token,state):
        card,refs=self.render(token,state)
        # История ограничена по числу строк и по Telegram UTF-16 лимиту.
        if len(card.text.encode('utf-16-le'))//2>3900:
            card=Card('<b>Источник слишком большой для этой карточки.</b> Используйте отдельную версию или расшифровку.',[[button('К результатам',self.callback_data(token,state,'results'))]])
            refs=[]
        info=dict(expires=state['expires'],sources=[(v['chat'],v['expires']) for v in refs],
                  references=[(v['version'],v['digest']) for v in refs])
        payload=dict(chat_id=state['owner'],text=card.text,parse_mode='HTML',link_preview_options={'is_disabled':True},
                     reply_markup={'inline_keyboard':card.keyboard},_journal_ui=info,
                     _journal_icon='contacts' if state['view']=='chats' else 'search')
        payload['_deep_search']=dict(token=token,revision=state['revision'])
        if state.get('message'):payload['message_id']=state['message']
        self.store.send('editMessageText' if state.get('message') else 'sendMessage',**payload)
        if getattr(self.store,'ui',None):
            job=self.archive.queue_boundary()
            for source in refs:
                self.store.db.execute('INSERT OR IGNORE INTO ju_delivery VALUES (?,?,?)',
                                     (job,bytes.fromhex(source['scope']),self.store.index(('ds_version',source['version']))))
        self.save(token,state)

    def command(self,owner,text):
        parts=text.strip().split(maxsplit=1)
        if parts and len(parts)==1 and parts[0] in ('/files_chat','/archive_export','/archive_export_csv'):
            self.open_picker(owner,target='files' if parts[0]=='/files_chat' else parts[0][1:])
            return True
        if not parts or parts[0] not in ('/search','/search_status','/search_next','/search_stop'):
            if self.input(owner,text):return True
            return super().command(owner,text)
        if self.store.get('owner')!=owner:return True
        if parts[0]=='/search_stop':
            token=self.store.get('ds_active',owner)
            if token:self.store.forget('ds_session',owner,token)
            self.store.forget('ds_active',owner);self.store.forget('ds_input',owner)
            self.store.forget('ds_legacy_exact',owner)
            self.store.forget(*self.session_key(owner))
            self.say(owner,'Поиск завершён.');return True
        if parts[0]=='/search_next':
            if self.store.get('ds_legacy_exact',owner):
                return super().command(owner,text)
            token=self.store.get('ds_active',owner);state=self.valid(owner,token) if token else None
            if not state:self.say(owner,'Активного поиска нет. /search');return True
            state['page']+=1;state['view']='results';state['revision']+=1
            self.send(token,state);return True
        token,state=self.new(owner)
        self.store.forget('ui_input',owner)
        if parts[0]=='/search_status':state['view']='status'
        elif len(parts)==2:
            # Exact без расширенных фильтров сохраняет прежнее окно/продолжение.
            if re.match(r'^(?:[1-9][0-9]{0,15}\s+)?--exact\s+.',parts[1]) and not re.search(r'--(?:from|to|chat|type|versions|incoming|outgoing|links|edited|transcript|attachment)\b',parts[1]):
                self.store.put(True,'ds_legacy_exact',owner,expires_at=state['expires'])
                return super().command(owner,text)
            try:
                if not self.contact_query(state,parts[1]):
                    query=parse_query(owner,parts[1],now=time.time(),zone=self.zone(owner))
                    state.update(query=query.query,mode=query.search_mode,filters=asdict(query.filters),notices=query.notices)
                    self.run_query(state)
            except (ValueError,sqlite3.Error):
                self.say(owner,'Не удалось выполнить запрос. Проверьте фильтры: /search --from ГГГГ-ММ-ДД --to ГГГГ-ММ-ДД --type voice запрос.');return True
        self.store.forget('ds_legacy_exact',owner)
        self.send(token,state);return True

    def input(self,owner,text):
        pending=self.store.get('ds_input',owner)
        if not pending or self.store.get('owner')!=owner:return False
        if text.startswith('/') and text!='/cancel':return False
        state=self.valid(owner,pending['token'])
        if not state:self.store.forget('ds_input',owner);return True
        try:
            if text=='/cancel':state['view']='chats' if pending['field'] in ('contact','alias') else 'home'
            elif pending['field']=='contact':
                state.update(view='chats',contact_query=text.strip()[:160],contact_page=0,contact_mode='all')
            elif pending['field']=='alias':
                chat=state['filters']['chat']
                self.archive.access.directory.set_preferences(owner,chat,alias='' if text.strip()=='-' else text)
                state['view']='chats'
            elif pending['field']=='period':
                values=text.strip().split()
                if len(values)!=2:raise ValueError('DATE_RANGE')
                q=parse_query(owner,f'--from {values[0]} --to {values[1]} дата',now=time.time(),zone=self.zone(owner))
                state['filters'].update(after=q.filters.after,before=q.filters.before)
                if state['query']:self.run_query(state)
                else:state['view']='home'
            else:
                if not self.contact_query(state,text.strip()):
                    query=parse_query(owner,text.strip(),now=time.time(),zone=self.zone(owner),filters=state['filters'],mode=state['mode'])
                    state.update(query=query.query,mode=query.search_mode,filters=asdict(query.filters),notices=query.notices)
                    self.run_query(state)
        except (ValueError,sqlite3.Error):
            self.say(owner,'Проверьте ввод: запрос до 200 символов; даты в формате ГГГГ-ММ-ДД ГГГГ-ММ-ДД. /cancel — отмена.');return True
        self.store.forget('ds_input',owner);state['revision']+=1;self.send(pending['token'],state);return True

    def callback(self,owner,query):
        if not isinstance(query,dict):return True
        data=query.get('data','')
        if not isinstance(data,str) or not data.startswith('ds:'):return False
        message=query.get('message') if isinstance(query.get('message'),dict) else {}
        sender=query.get('from') if isinstance(query.get('from'),dict) else {}
        chat=message.get('chat') if isinstance(message.get('chat'),dict) else {}
        if (self.store.get('owner')!=owner or sender.get('id')!=owner
                or chat.get('id')!=owner or type(message.get('message_id')) is not int
                or not isinstance(query.get('id'),str)):return True
        acknowledge=lambda text:self.store.send('answerCallbackQuery',callback_query_id=query['id'],text=text,_journal_owner=owner)
        match=re.fullmatch(r'ds:([0-9a-f]{12}):(\d{1,8}):([a-z0-9_.]{1,30})',data)
        if not match:acknowledge('Кнопка недоступна.');return True
        token,revision,action=match.groups();state=self.valid(owner,token)
        if not state or state['revision']!=int(revision) or state.get('message') not in (None,message.get('message_id')):
            acknowledge('Поиск устарел. /search');return True
        state['message']=message.get('message_id');requery=False
        if action=='stop':self.command(owner,'/search_stop');acknowledge('Поиск завершён.');return True
        if action in ('period','chats','filters','status','rebuild','search_settings'):state['view']=action
        elif action.startswith('nav.') and action[4:] in ('tasks','settings','files'):
            ui=getattr(self.store,'ui',None)
            if ui:
                self.store.forget('ds_input',owner)
                target=action[4:]
                new_token,new_state=ui.new(owner,target,view='all')
                new_state['message']=state['message']
                if target=='files':
                    ui.load_results(new_token,new_state,files=True)
                ui.save(new_token,new_state)
                ui.send(owner,ui.render(new_token,new_state),message=state['message'],state=new_state)
            acknowledge('Готово.');return True
        elif action=='results':state['view']='results' if state['query'] else 'home'
        elif action in ('next','prev'):state.update(page=max(0,state['page']+(1 if action=='next' else -1)),view='results')
        elif action=='input' or action=='period.input':
            self.store.put({'token':token,'field':'period' if action=='period.input' else 'query'},'ds_input',owner,expires_at=state['expires'])
            self.say(owner,'Введите две даты: ГГГГ-ММ-ДД ГГГГ-ММ-ДД. /cancel — отмена.' if action=='period.input' else 'Введите запрос до 200 символов. /cancel — отмена.')
        elif action.startswith('mode.') and action[5:] in MODES:
            state['mode']=action[5:];self.store.put(state['mode'],'ds_mode',owner);requery=True
        elif action=='reset':state['filters']=asdict(SearchFilters());requery=True
        elif action.startswith('type.') and action[5:] in TYPES:
            value=action[5:];state['filters']['media']=None if state['filters']['media']==value else value;requery=True
        elif action.startswith('toggle.') and action[7:] in ('links','edited','transcript'):
            key=action[7:];state['filters'][key]=not state['filters'][key];requery=True
        elif action.startswith('direction.') and action[10:] in ('incoming','outgoing'):
            value=action[10:];state['filters']['direction']=None if state['filters']['direction']==value else value;requery=True
        elif action.startswith('attachment.') and action[11:] in ('stored','unavailable'):
            value=action[11:];state['filters']['attachment']=None if state['filters']['attachment']==value else value;requery=True
        elif action=='versions':state['filters']['versions']='latest' if state['filters']['versions']=='all' else 'all';requery=True
        elif action.startswith('directory.') and state['view']=='chats':
            operation=action[10:]
            if operation in ('recent','favorite','last','all'):
                state.update(contact_mode=operation,contact_query='',contact_page=0)
            elif operation in ('next','prev'):
                state['contact_page']=max(0,state.get('contact_page',0)+(1 if operation=='next' else -1))
            elif operation in ('input','alias'):
                if operation=='alias' and not self.archive.access.allowed(owner,state['filters']['chat']):
                    acknowledge('Диалог недоступен.');return True
                self.store.put({'token':token,'field':'contact' if operation=='input' else 'alias'},
                               'ds_input',owner,expires_at=state['expires'])
                self.say(owner,'Введите имя, @тег или ссылку t.me. /cancel — отмена.' if operation=='input'
                         else 'Введите псевдоним или «-», чтобы убрать его.')
            elif operation=='star':
                chat=state['filters']['chat'];directory=self.archive.access.directory
                entry=next((v for v in directory.rows(owner,time.time()) if v.chat==chat),None)
                if not entry or not directory.set_preferences(owner,chat,favorite=not entry.favorite):
                    acknowledge('Диалог недоступен для изменения.');return True
            else:acknowledge('Действие недоступно.');return True
        elif action.startswith('chat.'):
            choice=action[5:]
            chat=None
            if choice=='all' and state.get('contact_target') not in ('archive_export','archive_export_csv'):pass
            elif choice.isdigit() and int(choice)<len(state.get('chat_choices',[])):
                chat=state['chat_choices'][int(choice)]
                if not self.archive.access.directory.choose(owner,chat):
                    acknowledge('Диалог больше недоступен.');return True
            else:acknowledge('Диалог недоступен.');return True
            target=state.get('contact_target','search')
            if target in ('archive_export','archive_export_csv'):
                self.archive.command(owner,f'/{target} {chat}')
                self.command(owner,'/search_stop')
                acknowledge('Экспорт запрошен.');return True
            if target=='files':
                ui=getattr(self.store,'ui',None)
                if ui:
                    new_token,new_state=ui.new(owner,'results',chat=chat)
                    new_state['message']=state['message'];ui.load_results(new_token,new_state,files=True)
                    ui.save(new_token,new_state)
                    ui.send(owner,ui.render(new_token,new_state),message=state['message'],state=new_state)
                acknowledge('Файлы открыты.');return True
            state['filters']['chat']=chat;requery=True
            pending_query=state.pop('contact_pending_query',None)
            if pending_query:
                try:
                    parsed=parse_query(owner,pending_query,now=time.time(),zone=self.zone(owner),
                                       filters=state['filters'],mode=state['mode'])
                except ValueError:
                    acknowledge('Проверьте запрос и фильтры.');return True
                if parsed.filters.chat!=chat:
                    acknowledge('В запросе уже выбран другой диалог.');return True
                state.update(query=parsed.query,mode=parsed.search_mode,filters=asdict(parsed.filters),notices=parsed.notices)
            elif not state['query']:
                self.store.put({'token':token,'field':'query'},'ds_input',owner,expires_at=state['expires'])
                state['input_hint']=True
        elif action.startswith('period.'):
            current=datetime.now(ZoneInfo(self.zone(owner)));midnight=current.replace(hour=0,minute=0,second=0,microsecond=0)
            periods={'today':(midnight,midnight+timedelta(days=1)),'yesterday':(midnight-timedelta(days=1),midnight),
                     'week':(midnight-timedelta(days=midnight.weekday()+7),midnight-timedelta(days=midnight.weekday())),
                     'days3':(current-timedelta(days=3),current)}
            if action[7:]=='clear':state['filters'].update(after=None,before=None);requery=True
            elif action[7:] in periods:
                start,end=periods[action[7:]];state['filters'].update(after=int(start.timestamp()),before=int(end.timestamp()));requery=True
        elif action=='rebuild.yes' and state['view']=='rebuild':self.index.rebuild();state['view']='status'
        elif action=='noop':acknowledge('Текущая страница.');return True
        elif action.startswith('pick.'):
            number=action[5:];visible=self.visible(state)
            reference=next((ref for ref,source in visible if number.isdigit() and ref['version']==int(number)),None)
            if not reference:acknowledge('Результат больше недоступен.');return True
            state.update(selected=reference,view='detail',detail_mode='message',context_shift=0)
        elif action in ('detail.prev','detail.next'):
            visible=self.visible(state);position=next((i for i,(ref,source) in enumerate(visible) if ref==state.get('selected')),None)
            target=position+(1 if action=='detail.next' else -1) if position is not None else -1
            if not 0<=target<len(visible):acknowledge('Соседний результат недоступен.');return True
            state.update(selected=visible[target][0],page=target//PAGE_SIZE,view='detail',detail_mode='message',context_shift=0)
        elif re.fullmatch(r'voice[.]\d{1,5}',action) and state.get('detail_mode')=='transcript':
            state.update(voice_page=int(action[6:]))
        elif action in ('context.prev','context.next'):
            state.update(view='detail',detail_mode='context',context_shift=state.get('context_shift',0)+(5 if action=='context.next' else -5))
        elif action.startswith(('open.','source.')):
            number=action.split('.')[1];visible=self.visible(state)
            if number.isdigit() and int(number)<len(state['results']) and any(ref==state['results'][int(number)] for ref,source in visible):state.update(selected=state['results'][int(number)],view='detail',detail_mode='context' if action.startswith('open.') else 'source')
        elif action.startswith('detail.') and action[7:] in ('source','context','history','transcript','message'):state.update(view='detail',detail_mode=action[7:],voice_page=0)
        elif action=='download':
            selected=state.get('selected') or {};source=self.index.read_source(selected.get('version',0))
            if source and source['digest']==selected.get('digest'):self.download(owner,source['version'])
        else:acknowledge('Действие недоступно.');return True
        if requery:
            if state['query']:self.run_query(state)
            else:state['view']='home'
        state['revision']+=1;self.send(token,state);acknowledge('Готово.');return True

    def download(self,owner,version):
        if self.index.read_source(version):return super().download(owner,version)
        self.say(owner,'Эта архивная копия недоступна.')
