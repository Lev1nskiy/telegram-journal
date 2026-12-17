"""Encrypted UI sessions. Existing archive/task authorities are checked on every action."""
import re
import secrets
import time
from html import escape, unescape
from journal_diff import atoms, markup, paginate, units
from journal_renderer import content_entities, Card, MODES, button, edit_card, deletion_card, task_manager, clock, quote
from journal_icons import CARD_ICONS,heading

TTL = 86400


class JournalUI:
    def __init__(self, store):
        self.store = store
        self.archive = store.archive
        store.db.executescript("""
          CREATE TABLE IF NOT EXISTS ju_sessions(key BLOB PRIMARY KEY);
          CREATE TRIGGER IF NOT EXISTS ju_session_remove AFTER DELETE ON state
            BEGIN DELETE FROM ju_sessions WHERE key=OLD.k; END;
          CREATE TABLE IF NOT EXISTS ju_delivery(id INTEGER NOT NULL,scope BLOB NOT NULL,task BLOB NOT NULL,
             PRIMARY KEY(id,task));
          CREATE INDEX IF NOT EXISTS ju_delivery_task ON ju_delivery(task);
          CREATE INDEX IF NOT EXISTS ju_delivery_scope ON ju_delivery(scope);
          CREATE TRIGGER IF NOT EXISTS ju_queue_remove AFTER DELETE ON queue
            BEGIN DELETE FROM ju_delivery WHERE id=OLD.id; END;
          CREATE TRIGGER IF NOT EXISTS ju_task_remove BEFORE DELETE ON jm_tasks
            BEGIN DELETE FROM queue WHERE id IN (SELECT id FROM ju_delivery WHERE task=OLD.identity); END;
        """)

    def task_accessible(self, owner, item, now=None):
        """Dialog/owner/deadline access check (status is checked separately)."""
        if not isinstance(item, dict) or self.store.get("owner") != owner:
            return False
        if item.get("owner") != owner:
            return False
        stamp = time.time() if now is None else now
        deadline = item.get("deadline", 0)
        numeric = (
            isinstance(deadline, (int, float)) and not isinstance(deadline, bool)
            and deadline == deadline and deadline not in (float("inf"), float("-inf"))
        )
        return bool(
            numeric and deadline > stamp
            and self.store.memory.active(owner, item)
            and self.archive.access.allowed(owner, item["chat"])
        )

    def task_allowed(self, owner, item):
        """Only active tasks are actionable in Task Manager and mass actions."""
        return (
            self.task_accessible(owner, item)
            and self.store.memory.is_active_status(item)
        )

    def mode(self, owner):
        value = self.store.get('notification_display_mode', owner)
        return value if value in MODES else 'detailed'

    def new(self, owner, kind, *, chat=None, deadline=None, **values):
        deadline = min(int(deadline or time.time()+TTL), int(time.time())+TTL)
        # Bound profile UI metadata; evicted cards fail closed without touching archive/tasks.
        count=self.store.db.execute('SELECT count(*) FROM ju_sessions').fetchone()[0]
        if count>=2000:
            self.store.db.execute('DELETE FROM state WHERE k IN (SELECT s.k FROM state s JOIN ju_sessions u ON u.key=s.k ORDER BY s.expires_at LIMIT ?)',(count-1999,))
        token = secrets.token_hex(6)
        state = dict(kind=kind, owner=owner, revision=0, expires=deadline, page=0, **values)
        if chat is not None: state['chat'] = chat
        self.save(token, state)
        return token, state

    def save(self, token, state):
        self.store.put(state, 'ui_card', state['owner'], token, expires_at=state['expires'])
        self.store.db.execute('INSERT OR IGNORE INTO ju_sessions VALUES (?)',(self.store.index(('ui_card',state['owner'],token)),))
        if state.get('chat') is not None:
            self.archive.track_cache(('ui_card', state['owner'], token), state['owner'], state['chat'])

    def cb(self, token, state, action):
        return 'ju:' + token + ':' + str(state['revision']) + ':' + action

    def send(self, owner, card, *, message=None, state=None):
        if units(unescape(re.sub('<[^>]+>', '', card.text))) > 4096:
            raise ValueError('UI message too long')
        payload = dict(chat_id=owner, text=card.text, parse_mode='HTML',
                       link_preview_options={'is_disabled': True}, reply_markup={'inline_keyboard': card.keyboard})
        if state:
            payload['_journal_icon']='files' if state.get('files') else CARD_ICONS.get(state['kind'],'info')
            sources = []
            if state.get('chat') is not None:
                sources = [(state['chat'], state['expires'])]
            elif state['kind'] in ('tasks','digest'):
                sources = [(i['chat'],i['deadline']) for i in self.store.memory.active_tasks(owner)]
                sources = [(chat, deadline) for chat, deadline in sources
                           if self.archive.access.allowed(owner, chat)]
            elif state['kind']=='results':
                sources=[(data['chat_id'],deadline) for version,data,deadline in self.result_rows(state)]
            payload['_journal_ui'] = {'expires': state['expires'], 'sources': sources}
        if message: payload['message_id'] = message
        boundary = self.archive.queue_boundary()
        self.store.send('editMessageText' if message else 'sendMessage', **payload)
        if state and state['kind']=='results':
            job_id=self.archive.queue_boundary()
            for version,data,deadline in self.result_rows(state):
                self.store.db.execute('INSERT OR IGNORE INTO ju_delivery VALUES (?,?,?)',(job_id,self.archive.scope(owner,data['chat_id']),self.store.index(('ui_version',version))))
        if state and state['kind'] in ('tasks','digest'):
            job_id=self.archive.queue_boundary()
            for item in self.store.memory.active_tasks(owner):
                self.store.db.execute('INSERT OR IGNORE INTO ju_delivery VALUES (?,?,?)',
                     (job_id,self.archive.scope(owner,item['chat']),self.store.index(('memory_task',owner,item['id']))))
        if state and state.get('chat') is not None:
            self.archive.tag(boundary, self.archive.scope(owner, state['chat']), state['expires'])

    def notification(self, owner, ident, previous, latest, deadline, observed=None):
        row = self.store.db.execute('SELECT scope FROM ja_messages WHERE id=?', (ident,)).fetchone()
        if not row: return
        data = self.archive.version(latest) if latest else None
        obs = self.store.unpack(self.store.db.execute('SELECT observation FROM ja_messages WHERE id=?', (ident,)).fetchone()[0])
        chat = obs['chat_id']
        token, state = self.new(owner, 'deleted' if observed is not None else 'edit', chat=chat,
                                deadline=deadline, ident=ident, previous=previous, latest=latest,
                                observed=observed, mode=self.mode(owner))
        self.send(owner, self.render(token, state), state=state)

    def allowed(self, state):
        owner = state['owner']
        if self.store.get('owner') != owner or state['expires'] <= time.time(): return False
        if state.get('chat') is None: return True
        return self.archive.access.allowed(owner, state['chat'])

    def versions(self, state):
        condition='m.id=? AND m.scope=? AND m.retain_until>?'
        params=[state['ident'],self.archive.scope(state['owner'],state['chat']),int(time.time())]
        if not state.get('history'):
            condition+=' AND v.id IN (?,?)';params.extend([state['latest'],state['previous']])
        rows = self.store.db.execute('SELECT v.id,v.data,v.availability FROM ja_versions v JOIN ja_messages m ON m.id=v.msg WHERE '+condition,params).fetchall()
        versions = []
        for ident, blob, availability in rows:
            data = self.store.unpack(blob)
            data['content_availability'] = availability
            versions.append((ident, data))
        return sorted(versions, key=lambda p: (p[1].get('edited_at') or p[1]['sent_at'], p[0]))

    def render(self, token, state):
        callback = lambda action: self.cb(token, state, action)
        owner = state['owner']; memory = self.store.memory
        zone = memory.zone(owner)
        if state.get('confirm_clear'):
            active = memory.active_tasks(owner)
            return Card(
                '<b>Очистить все задачи?</b>\n'
                f'Активных задач: {len(active)}. Напоминания и очередь будут отменены.\n'
                'Архив, настройки, Story Insights, согласия и утренние приветствия сохранятся.\n'
                'Действие нельзя отменить.',
                [[button('Очистить все задачи', callback('clear.confirm')),
                  button('Отмена', callback('clear.cancel'))]],
            )
        if state['kind']=='digest':
            return self.store.briefing.render(owner,page=state['page'],nav=callback) or Card('Открытых задач нет.',[])
        if state['kind'] in ('edit', 'deleted'):
            rows = self.versions(state); lookup = dict(rows)
            latest = lookup.get(state['latest']); previous = lookup.get(state['previous'])
            if state.get('history'):
                if not rows: return Card('Доступных версий нет.', [[button('Назад', callback('back'))]])
                index = max(0, min(state.get('history_index', len(rows)-1), len(rows)-1))
                data = rows[index][1]
                if state.get('history_diff') and index:
                    card = edit_card(rows[index-1][1], data, page=state['page'], zone=zone, content=self.archive.content)
                else:
                    pages = paginate(atoms(self.archive.content(data), content_entities(data,self.archive.content(data))), 2400)
                    page = max(0, min(state['page'], len(pages)-1))
                    card = Card('<b>История изменений</b>\n' + escape(self.archive.author(data)) + '\n'
                                + clock(data.get('edited_at') or data['sent_at'], zone) + '\n' + quote(markup(pages[page])), [], len(pages), page)
                text = card.text + f'\nВерсия {index+1}/{len(rows)}'
                keys = [[button('‹ Версия', callback('version.'+str(max(0,index-1)))), button('Версия ›', callback('version.'+str(min(len(rows)-1,index+1))))],
                        [button('Текст / сравнение', callback('compare')), button('К карточке', callback('back'))]]
                state['history_index'] = index
            else:
                if not latest and state['kind'] == 'edit': return Card('Архивная версия недоступна.', [])
                card = (deletion_card(latest, state['observed'], page=state['page'], zone=zone, content=self.archive.content)
                        if state['kind'] == 'deleted' else edit_card(previous, latest, mode=state['mode'], page=state['page'], zone=zone, content=self.archive.content))
                text = card.text
                keys = []
                if state['kind'] == 'edit':
                    if state.get('collapsed'):
                        text = text.split('\n\n',1)[0]
                        card = Card(text, [], 1, 0)
                    keys.append([button('Раскрыть ↓' if state.get('collapsed') else 'Свернуть ↑', callback('toggle')), button('История', callback('history'))])
                elif rows: keys.append([button('История', callback('history'))])
            state['page'] = card.page
            if card.pages > 1:
                keys.append([button('‹ Часть', callback('page.'+str(max(0,card.page-1)))), button(f'{card.page+1}/{card.pages}', callback('page.'+str(card.page))), button('Часть ›', callback('page.'+str(min(card.pages-1,card.page+1))))])
            if getattr(self.store.search,'deep',False):
                keys.append([button('Искать в диалоге',callback('nav.scoped'))])
                if latest:keys.append([button('Связанные сообщения',callback('nav.related'))])
            return Card(text, keys, card.pages, card.page)
        if state['kind']=='results':
            from archive_search import excerpt
            lines=[heading('files','Файлы') if state.get('files') else heading('deep_search','Поиск')];keys=[]
            for version,data,deadline in self.result_rows(state):
                lines += ['\n'+escape(self.archive.author(data))+' · '+clock(data.get('edited_at') or data['sent_at'],zone),quote(escape(excerpt(data.get('message_text') or '',[])))]
                if data.get('media_type') and data.get('content_availability') not in ('stored', 'restricted'):
                    lines.append(escape(self.archive.content(dict(data, message_text=''))))
                    if data.get('content_availability')=='telegram_size_limit' and data.get('file_id'):
                        lines.append("Можно запросить оригинал, пока он доступен Telegram.")
                        keys.append([button('Запросить в Telegram',callback('original.'+str(version)))])
                if data.get('media_type') and data.get('content_availability')=='stored':
                    label=self.archive.media_types[data['media_type']][1]
                    row=[button('Скачать · '+label,callback('file.'+str(version)))]
                    if getattr(self.store.search,'deep',False):
                        row.append(button('Сообщение',callback('file_source.'+str(version))))
                    keys.append(row)
            if len(lines)==1:lines.append('\nДоступных совпадений нет.')
            if state.get('more'):keys.append([button('Далее',callback('results.next'))])
            if state.get('files') and getattr(self.store.search,'deep',False):
                keys.append([button('Выбрать диалог',callback('nav.file_chat'))])
            keys += [[button('Новый поиск',callback('nav.search')),button('Задачи',callback('nav.tasks'))],[button('Файлы',callback('nav.files')),button('Настройки',callback('nav.settings'))]]
            lines.append('\nДо 3 результатов на странице; окно поиска — до 1500 версий.')
            return Card('\n'.join(lines),keys)
        if state['kind'] == 'task':
            item=memory.get_task(owner,state['task'])
            if not item or not self.task_accessible(owner,item):
                return Card('Эта задача больше не активна.', [[button('Мои задачи', callback('nav.tasks'))]])
            from journal_renderer import task_notification
            from memory_tasks import LABELS, ACTIVE
            prefix=state.get('prefix','Задача сохранена')
            if item['status']=='COMPLETED':prefix='Задача выполнена'
            elif item['status']=='CANCELLED':prefix='Задача отменена'
            text=escape(task_notification(item,prefix,LABELS))
            actions=[]
            if item['status'] in ACTIVE:
                ident=item['id']; rev=str(item['revision'])
                if item['status']=='NEEDS_CONFIRMATION':
                    actions.append([button('Подтвердить',callback('confirm.'+ident+'.'+rev)),
                                    button('Это не задача',callback('false_positive.'+ident+'.'+rev))])
                    actions.append([button('Подробнее' if not state.get('expanded') else 'Свернуть',
                                           callback('more.'+ident+'.'+rev))])
                    if state.get('expanded'):
                        actions.append([button('Отменить',callback('cancel.'+ident+'.'+rev))])
                else:
                    actions.append([button('Выполнено',callback('done.'+ident+'.'+rev)),
                                    button('Изменить',callback('edit.'+ident+'.'+rev))])
                    actions.append([button('Подробнее' if not state.get('expanded') else 'Свернуть',
                                           callback('more.'+ident+'.'+rev)),
                                    button('Это не задача',callback('false_positive.'+ident+'.'+rev))])
                    if state.get('expanded'):
                        actions.append([button('Отложить на час',callback('snooze.'+ident+'.'+rev)),
                                        button('Отменить',callback('cancel.'+ident+'.'+rev))])
                        actions.append([button('Изменить срок',callback('due.'+ident+'.'+rev)),
                                        button('Верно',callback('correct.'+ident+'.'+rev))])
            actions.append([button('Мои задачи',callback('nav.tasks'))])
            if getattr(self.store.search,'deep',False):
                actions.append([button('Источник',callback('nav.source')),
                                button('Искать в диалоге',callback('nav.scoped'))])
            return Card(text,actions)
        if state['kind']=='briefing':return self.store.briefing.settings_card(owner,callback)
        if state['kind'] == 'settings':
            from journal_broadcast import CATEGORIES, preferences
            project = preferences(self.store)
            mode = self.mode(owner)
            return Card('<b>⚙️ Настройки · Внешний вид</b>\nУведомления: ' + {'detailed':'подробные','inline':'встроенные','compact':'компактные'}[mode]
                        + '\nРедактирования всегда показывают отдельные «Было» и «Стало». Настройки профиля сохранены.\nУведомления проекта:',
                        [[button(('✓ ' if mode == m else '')+label, callback('default.'+m))] for m,label in [('detailed','Подробно'),('inline','Встроенно'),('compact','Компактно')]]
                        + [[button(('✓ ' if project[k] else '○ ')+label,callback('project.'+k))] for k,label in CATEGORIES.items()]
                        + [[button('☀️ Утренняя сводка',callback('brief.open'))],[button('Задачи',callback('nav.tasks'))]])
        if state['kind'] == 'tasks':
            # Single authoritative source of active tasks for every UI view.
            items = memory.active_tasks(owner, now=int(time.time()))
            active_ids = {item['id'] for item in items}
            state['source_chats'] = sorted({item['chat'] for item in items})
            state['bulk'] = [ident for ident in (state.get('bulk') or []) if ident in active_ids]
            if state.get('selected') not in active_ids:
                state['selected'] = None
            if state.get('view') == 'bulk':
                selected_ids = set(state.get('bulk') or [])
                lines = ['<b>Массовые действия</b>', f'Выбрано: {len(selected_ids)}']
                keys = []
                if not items:
                    lines.append('\nНет активных задач для массовых действий.')
                    keys.append([button('Назад', callback('view.all'))])
                    return Card('\n'.join(lines), keys)
                for index, item in enumerate(items[:5], 1):
                    mark = '✓' if item['id'] in selected_ids else '○'
                    lines.append(f'\n{mark} {escape(item["body"][:120])}')
                    keys.append([button(f'{mark} Задача · {index}', callback('bulk.toggle.' + item['id']))])
                keys += [
                    [button('Выполнить выбранные', callback('bulk.done')),
                     button('Отменить выбранные', callback('bulk.cancel'))],
                    [button('Удалить выбранные', callback('bulk.delete')),
                     button('Назад', callback('view.all'))],
                ]
                return Card('\n'.join(lines), keys)
            if state.get('view') == 'cleanup':
                candidates = memory.cleanup_candidates(owner, int(time.time()), limit=10)
                lines = ['<b>Помощник очистки</b>',
                         'Вероятно ошибочные старые задачи. Автоматически ничего не удаляется.']
                keys = []
                if not items:
                    lines.append('\nНет активных задач для очистки.')
                elif not candidates:
                    lines.append('\nКандидатов нет.')
                for index, item in enumerate(candidates, 1):
                    lines.append(f'\n{index}. {escape(item["body"][:140])}')
                    keys.append([
                        button('Это не задача', callback('cleanup.reject.' + item['id'])),
                        button('Оставить', callback('cleanup.keep.' + item['id'])),
                    ])
                keys.append([button('Назад', callback('view.all'))])
                return Card('\n'.join(lines), keys)
            card = task_manager(items, view=state.get('view','all'), page=state['page'], selected=state.get('selected'),
                                zone=zone, now=int(time.time()), callback=callback)
            if state.get('notice'):
                card = Card(escape(state['notice']) + '\n\n' + card.text, card.keyboard, card.pages, card.page)
            return card
        if state['kind'] == 'prompt':
            return Card(state['prompt'], [[button('К задачам', callback('nav.tasks')),button('Настройки',callback('nav.settings'))]])
        raise ValueError('Unsupported UI card')

    def task_notify(self,item,prefix):
        token,state=self.new(item['owner'],'task',chat=item['chat'],deadline=item['deadline'],task=item['id'],prefix=prefix)
        self.send(item['owner'],self.render(token,state),state=state)

    def command(self, owner, text):
        if self.store.get('owner') != owner: return False
        command = text.strip()
        if command not in ('/settings','/tasks','/reminders','/briefing','/tasks_clear'): return False
        self.store.forget('ds_input',owner)
        self.store.forget('ui_input',owner)
        kind = 'briefing' if command=='/briefing' else 'settings' if command == '/settings' else 'tasks'
        token,state = self.new(owner,kind,view='scheduled' if command=='/reminders' else 'all')
        if command == '/tasks_clear':
            if len(command.split()) == 1:
                state['confirm_clear'] = True
        card = self.render(token,state); self.save(token,state); self.send(owner,card,state=state); return True

    def ack(self, owner, query, text):
        self.store.send('answerCallbackQuery',callback_query_id=query['id'],text=text,_journal_owner=owner)

    def callback(self, owner, query):
        if not isinstance(query, dict):
            return True
        data = query.get('data','')
        if not isinstance(data,str) or not data.startswith('ju:'): return False
        message = query.get('message') if isinstance(query.get('message'), dict) else {}
        sender = query.get('from') if isinstance(query.get('from'), dict) else {}
        chat = message.get('chat') if isinstance(message.get('chat'), dict) else {}
        if (self.store.get('owner') != owner or sender.get('id') != owner
                or chat.get('id') != owner or type(message.get('message_id')) is not int): return True
        match = re.fullmatch(r'ju:([0-9a-f]{12}):(\d{1,8}):([a-z0-9_.-]{1,39})', data)
        if not match:
            self.ack(owner,query,'Кнопка недоступна.'); return True
        token,revision,action = match.groups(); state=self.store.get('ui_card',owner,token)
        if (not state or not self.allowed(state) or state['revision'] != int(revision)
                or state.get('message') not in (None,message['message_id'])):
            self.ack(owner,query,'Карточка устарела или недоступна. /tasks'); return True
        state['message'] = message['message_id']
        if action.startswith(('version.', 'page.', 'file.')):
            suffix = action.split('.', 1)[1]
            if not re.fullmatch(r'[0-9]{1,16}', suffix):
                self.ack(owner, query, 'Кнопка недоступна.'); return True
        response = 'Готово.'
        if state['kind']=='digest' and re.fullmatch(r'digest[.]\d{1,8}',action):
            state['page']=int(action.split('.')[1])
        elif action.startswith('brief.') and state['kind'] in ('settings','briefing'):
            response=self.store.briefing.action(owner,action,state,token)
        elif action == 'toggle' and state['kind'] == 'edit':
            state.update(collapsed=not state.get('collapsed'),page=0,history=False)
        elif action.startswith('mode.') and state['kind'] == 'edit' and action[5:] in MODES:
            # Old live cards remain usable; no legacy per-character presentation.
            state.update(mode='detailed',collapsed=action[5:]!='detailed',page=0,history=False)
        elif action == 'history' and state['kind'] in ('edit','deleted'):
            state.update(history=True,page=0)
        elif action.startswith('version.') and state.get('history'):
            state.update(history_index=int(action[8:]),page=0)
        elif action == 'compare' and state.get('history'):
            state['history_diff'] = not state.get('history_diff'); state['page']=0
        elif action == 'back': state.update(history=False,page=0)
        elif action.startswith('page.'): state['page']=int(action[5:])
        elif action.startswith('default.') and state['kind']=='settings' and action[8:] in MODES:
            self.store.put(action[8:],'notification_display_mode',owner)
        elif action.startswith('project.') and state['kind']=='settings':
            from journal_broadcast import CATEGORIES, preferences
            category=action[8:]
            if category not in CATEGORIES:return True
            project=preferences(self.store);project[category]=not project[category]
            self.store.put(project,'broadcast_preferences',owner)
        elif action.startswith('view.') and state['kind']=='tasks' and action[5:] in ('all','today','overdue','summary','scheduled'):
            state.update(view=action[5:],page=0,selected=None,confirm_clear=False)
        elif action == 'clear.ask' and state['kind'] == 'tasks':
            state['confirm_clear'] = True
        elif action == 'clear.cancel' and state['kind'] == 'tasks':
            state['confirm_clear'] = False
        elif action == 'clear.confirm' and state['kind'] == 'tasks':
            try:
                result = self.store.memory.clear_all_tasks(state['owner'], int(time.time()))
            except Exception:
                # Transaction rolled back; never report success or show a stale notice.
                state.update(confirm_clear=False, selected=None, view='all', page=0, bulk=[], notice=None)
                response = 'Не удалось очистить задачи. Изменения отменены.'
            else:
                state.update(confirm_clear=False, selected=None, view='all', page=0, bulk=[],
                             notice='Активные задачи очищены. Архив, настройки, согласия и утренние приветствия сохранены.')
                response = f"Очищено задач: {result.get('cleared', 0)}."
        elif action == 'bulk.open' and state['kind'] == 'tasks':
            state.update(view='bulk', selected=None, page=0, confirm_clear=False)
        elif action.startswith('bulk.toggle.') and state['kind'] == 'tasks' and state.get('view') == 'bulk':
            ident = action[12:]
            item = self.store.memory.get_task(owner, ident)
            if not item or not self.task_allowed(owner, item):
                self.ack(owner, query, 'Эта задача больше не активна.'); return True
            selected = set(state.get('bulk') or [])
            selected.symmetric_difference_update({ident})
            state['bulk'] = sorted(selected)
        elif action.startswith('bulk.') and state['kind'] == 'tasks' and state.get('view') == 'bulk' and action in ('bulk.done','bulk.cancel','bulk.delete'):
            selected = set(state.get('bulk') or [])
            done = 0
            active_ids = {item['id'] for item in self.store.memory.active_tasks(owner)}
            for ident in sorted(selected & active_ids):
                item = self.store.memory.get_task(owner, ident)
                if not item or not self.task_allowed(owner, item):
                    continue
                if action == 'bulk.delete':
                    ok = self.store.memory.reject_task(owner, item, reason='bulk_delete', now=int(time.time()))
                else:
                    status = 'COMPLETED' if action == 'bulk.done' else 'CANCELLED'
                    self.store.memory.update_task(item, status=status, notify=False)
                    ok = True
                if ok:
                    done += 1
            state['bulk'] = []
            response = f'Обработано задач: {done}.'
        elif action == 'cleanup.open' and state['kind'] == 'tasks':
            state.update(view='cleanup', selected=None, page=0, confirm_clear=False)
        elif action.startswith('cleanup.') and state['kind'] == 'tasks' and state.get('view') == 'cleanup':
            ident = action.partition('.reject.')[2] if '.reject.' in action else action.partition('.keep.')[2]
            if not ident:
                self.ack(owner, query, 'Эта задача больше не активна.'); return True
            item = self.store.memory.get_task(owner, ident)
            if not item or not self.task_allowed(owner, item):
                self.ack(owner, query, 'Эта задача больше не активна.'); return True
            ok = self.store.memory.apply_cleanup(owner, ident, accept=('.reject.' in action), now=int(time.time()))
            response = 'Задача удалена как не задача.' if '.reject.' in action and ok else 'Задача оставлена.' if ok else 'Эта задача больше не активна.'
        elif action.startswith('select.') and state['kind']=='tasks':
            ident=action[7:]; item=self.store.memory.get_task(owner,ident)
            if not item or not self.task_allowed(owner,item):
                self.ack(owner,query,'Эта задача больше не активна.');return True
            state['selected']=None if state.get('selected')==ident else ident
        elif action.startswith('nav.'):
            self.store.forget('ui_input',owner)
            target=action[4:]
            if target in ('tasks','settings'):
                state.update(kind=target,page=0,selected=None,view='all');state.pop('chat',None)
            elif target=='search':
                if getattr(self.store.search,'deep',False):
                    self.store.search.open(owner,message=state['message'],await_query=True)
                    self.ack(owner,query,'Поиск открыт.');return True
                state.pop('chat',None);state.update(kind='prompt',prompt='Отправь поисковый запрос (до 200 символов). Ищу только в доступных архивах этого профиля.\n/cancel — отменить ввод.')
                self.store.put({'token':token,'field':'search'},'ui_input',owner,expires_at=min(state['expires'],int(time.time())+300))
            elif target=='files':
                state.pop('chat',None);self.load_results(token,state,files=True)
            elif target=='file_chat' and state.get('files') and getattr(self.store.search,'deep',False):
                self.store.search.open_picker(owner,target='files',message=state['message'])
                self.ack(owner,query,'Выберите диалог.');return True
            elif target in ('scoped','source','related') and getattr(self.store.search,'deep',False):
                chat=state.get('chat');version=state.get('latest')
                if state['kind']=='task' and target=='source':
                    item=self.store.memory.get_task(owner,state['task'])
                    if not item or not self.task_allowed(owner,item):
                        self.ack(owner,query,'Эта задача больше не активна.');return True
                    identity=self.store.index(('ja_message',owner,item['cid'],chat,item.get('source_mid',item['mid'])))
                    row=self.archive.select(identity);version=row[2] if row else None
                if target=='scoped':
                    opened=self.store.search.open(owner,message=state['message'],await_query=True,chat=chat) if chat else None
                else:
                    opened=version and self.store.search.open_source(owner,version,chat=chat,message=state['message'],
                                                                     context=target=='related')
                self.ack(owner,query,'Открыто.' if opened else 'Источник недоступен.');return True
            else:return True
        elif action=='results.next' and state['kind']=='results':
            self.load_results(token,state,files=state.get('files',False),next_page=True)
        elif action.startswith('original.') and state['kind']=='results':
            version=action[9:]
            visible=any(str(row[0])==version for row in self.result_rows(state))
            ok=visible and self.archive.request_original(owner,int(version))
            self.ack(owner,query,'Запрос отправлен. Архивной копии нет.' if ok else 'Оригинал недоступен.')
            return True
        elif action.startswith('file.') and state['kind']=='results':
            version=int(action[5:])
            if version in state.get('results',[]):self.store.search.download(owner,version)
            else:response='Файл недоступен.'
        elif action.startswith('file_source.') and state['kind']=='results' and getattr(self.store.search,'deep',False):
            candidate=action[12:]
            row=next((r for r in self.result_rows(state) if candidate.isdigit() and r[0]==int(candidate)),None)
            opened=row and self.store.search.open_source(owner,row[0],chat=row[1]['chat_id'],message=state['message'])
            self.ack(owner,query,'Открыто.' if opened else 'Источник недоступен.');return True
        elif state['kind'] in ('tasks','task'):
            response=self.task_action(owner,action,state,token)
        else:
            self.ack(owner,query,'Кнопка недоступна.');return True
        state['revision']+=1
        card=self.render(token,state);self.save(token,state);self.send(owner,card,message=state['message'],state=state)
        self.ack(owner,query,response);return True

    def task_action(self,owner,action,state,token):
        match=re.fullmatch(r'(done|cancel|snooze|edit|confirm|due|false_positive|correct|more)\.([0-9a-f]{12})\.(\d{1,8})',action)
        if not match:return 'Действие недоступно.'
        action,ident,revision=match.groups();memory=self.store.memory;item=memory.get_task(owner,ident)
        if not item or not self.task_allowed(owner,item):
            return 'Эта задача больше не активна.'
        if item['revision']!=int(revision):
            return 'Задача уже изменена.'
        if action == 'more':
            state['expanded'] = not state.get('expanded', False)
            return 'Подробнее открыто.'
        if action in ('edit','due'):
            self.store.put(dict(token=token,ident=ident,revision=item['revision'],field='edit' if action=='edit' else 'due'),
                           'ui_input',owner,expires_at=min(item['deadline'],int(time.time())+600))
            self.archive.track_cache(('ui_input',owner),owner,item['chat'])
            state.update(kind='prompt',prompt='Отправь новый текст (до 400 символов) или уточнение.\n'
                         'Срок: завтра в 17:00\nИсполнитель: я/мы/собеседник\n'
                         'Приоритет: высокий/обычный/низкий\nКатегория: Работа\n/cancel — отменить ввод.')
            return 'Жду изменение задачи.'
        if action=='snooze':
            from journal_nlp import temporal
            when=temporal('через час',int(time.time()),memory.zone(owner))
            if when.due>=item['deadline']:return 'Срок выходит за период хранения.'
            memory.update_task(item,when=when,notify=False)
        elif action=='correct':
            item['feedback']='correct_by_user'
            memory.update_task(item,notify=False)
        elif action=='false_positive':
            memory.reject_task(owner,item,reason='misclassified',now=time.time())
            state['selected']=None
            state['expanded']=False
            return 'Задача удалена и отмечена как не задача.'
        else:
            item['feedback']={'done':'completed_by_user','cancel':'cancelled_by_user','confirm':'confirmed_by_user'}.get(action,action)
            status={'done':'COMPLETED','cancel':'CANCELLED','confirm':'SCHEDULED' if item.get('due') else 'PENDING'}[action]
            memory.update_task(item,status=status,notify=False)
        state['selected']=None
        state['expanded']=False
        return 'Задача обновлена.'

    def result_rows(self,state):
        result=[];owner=state['owner']
        for version in state.get('results',[])[:3]:
            if getattr(self.store.search,'deep',False) and self.store.search.index.read_source(version) is None:continue
            row=self.store.db.execute('SELECT m.scope,m.retain_until,v.data,v.availability FROM ja_versions v JOIN ja_messages m ON m.id=v.msg WHERE v.id=? AND m.retain_until>?',(version,int(time.time()))).fetchone()
            if not row or row[3]=='restricted':continue
            data=self.store.unpack(row[2]);chat=data['chat_id']
            if row[0]!=self.archive.scope(owner,chat) or not self.archive.access.allowed(owner,chat):continue
            data['content_availability']=row[3];result.append((version,data,row[1]))
        return result

    def load_results(self,token,state,*,files=False,query='',next_page=False):
        from archive_search import ArchiveSearch
        results=[]
        class Presenter:
            def record(self,version):results.append(version)
            def status(self,text):pass
        search=ArchiveSearch(self.store,self.archive.notify,self.archive.fmt_time,presenter=Presenter(),session_token=token)
        command=('/files_next' if files else '/search_next') if next_page else (
            '/files' + (' ' + str(state['chat']) if state.get('chat') is not None else '') if files else '/search '+query)
        search.command(state['owner'],command)
        session=self.store.get(*search.session_key(state['owner']))
        # Search sessions contain IDs/query only and share the same bounded TTL as command search.
        key=self.store.index(search.session_key(state['owner']))
        if session:self.store.db.execute('INSERT OR IGNORE INTO ju_sessions VALUES (?)',(key,))
        state.update(kind='results',files=files,results=results,more=bool(session),page=0,expires=min(state['expires'],int(time.time())+300))

    def input(self,owner,text):
        pending=self.store.get('ui_input',owner)
        if not pending:return False
        if text.startswith('/') and text!='/cancel':return False
        state=self.store.get('ui_card',owner,pending['token']);memory=self.store.memory
        if pending.get('field')=='search':
            if not state or not self.allowed(state):self.store.forget('ui_input',owner);return False
            if text!='/cancel' and not 1<=len(text.strip())<=200:
                self.store.say(owner,'Запрос: от 1 до 200 символов или /cancel.');return True
            if text=='/cancel':state.update(kind='tasks',view='all',page=0)
            else:self.load_results(pending['token'],state,query=text.strip())
            self.store.forget('ui_input',owner);state['revision']+=1
            card=self.render(pending['token'],state);self.save(pending['token'],state);self.send(owner,card,message=state.get('message'),state=state);return True
        if pending.get('field','').startswith('briefing.'):
            if not state or not self.allowed(state):self.store.forget('ui_input',owner);return False
            try:self.store.briefing.input(owner,pending['field'],text)
            except ValueError as error:self.store.say(owner,str(error));return True
            self.store.forget('ui_input',owner);state['revision']+=1;state['kind']='briefing'
            self.save(pending['token'],state);self.send(owner,self.render(pending['token'],state),message=state.get('message'),state=state);return True
        item=memory.get_task(owner,pending['ident'])
        if not state or not item or not self.task_allowed(owner,item) or item['revision']!=pending['revision']:
            self.store.forget('ui_input',owner)
            if state:
                state.update(kind='tasks', view='all', selected=None, page=0, expires=state['expires'])
                state['revision'] += 1
                card = self.render(pending['token'], state)
                self.save(pending['token'], state)
                self.send(owner, card, message=state.get('message'), state=state)
                return True
            return False
        if text!='/cancel':
            if pending.get('field')=='due' or text.lower().startswith('срок:'):
                from journal_nlp import temporal
                when=temporal(text[5:].strip() if text.lower().startswith('срок:') else text.strip(),int(time.time()),memory.zone(owner))
                if not when.due or not time.time()<when.due<item['deadline']:
                    self.store.say(owner,'Срок не распознан. Напиши «срок: завтра в 17:00» или /cancel.');return True
                memory.update_task(item,when=when,notify=False)
            elif text.lower().startswith('приоритет:'):
                priority={'высокий':'high','обычный':'normal','низкий':'low'}.get(text.split(':',1)[1].strip().lower())
                if not priority:
                    self.store.say(owner,'Приоритет: высокий, обычный или низкий. /cancel');return True
                item['priority']=priority;memory.update_task(item,notify=False)
            elif text.casefold().startswith('исполнитель:'):
                assignee={'я':'owner','мы':'joint','собеседник':'peer'}.get(text.split(':',1)[1].strip().casefold())
                if not assignee:
                    self.store.say(owner,'Исполнитель: я, мы или собеседник. /cancel');return True
                item.update(
                    assignee=assignee,
                    executor={'owner':'OWNER','joint':'JOINT','peer':'COUNTERPART'}.get(assignee,'UNKNOWN'),
                    user_corrected=True,
                    feedback='assignee_corrected_by_user',
                )
                memory.update_task(item,notify=False)
            elif text.lower().startswith('категория:'):
                category=text.split(':',1)[1].strip()
                if not 1<=len(category)<=60:
                    self.store.say(owner,'Категория: от 1 до 60 символов. /cancel');return True
                item['category']=category;memory.update_task(item,notify=False)
            elif 0<len(text.strip())<=400:
                item['body']=text.strip();memory.update_task(item,notify=False)
            else:
                self.store.say(owner,'Нужен текст от 1 до 400 символов или /cancel.');return True
        self.store.forget('ui_input',owner);state.update(kind='tasks',view='all',selected=None,page=0,revision=state['revision']+1);state.pop('chat',None)
        card=self.render(pending['token'],state);self.save(pending['token'],state)
        self.send(owner,card,message=state.get('message'),state=state);return True
