"""Компактный master/detail над неизменным поисковым снимком Deep Search V2."""
from html import escape
import time
from archive_search import PAGE_SIZE,excerpt
from journal_renderer import Card,button,clock,quote


def clip(text,budget=2200):
    raw=str(text or '')
    if len(raw.encode('utf-16-le'))//2<=budget:return raw
    return raw.encode('utf-16-le')[:budget*2].decode('utf-16-le',errors='ignore')+'… (показана часть текста)'


def escaped_clip(text,budget=2200):
    parts=[];used=0
    for char in str(text or ''):
        piece=escape(char);size=len(piece.encode('utf-16-le'))//2
        if used+size>budget:return ''.join(parts)+'… (показана часть текста)'
        parts.append(piece);used+=size
    return ''.join(parts)


def render(search,token,state):
    from deep_search import MODES
    cb=lambda action:search.callback_data(token,state,action)
    b=lambda label,action:button(label,cb(action))
    visible=search.visible(state);zone=search.zone(state['owner']);view=state['view']
    if view=='search_settings':
        filters=state['filters'];active=sum(value not in (None,False,'all') for value in filters.values())
        return Card('<b>⚙️ Настройки поиска</b>\nРежим: '+MODES[state['mode']]+f'\nАктивных фильтров: {active}',
          [[b('🔎 Гибридный','mode.hybrid'),b('🧠 По смыслу','mode.semantic')],[b('🎯 Точный','mode.exact')],
           [b('📅 Период','period'),b('💬 Чат','chats')],[b('📎 Тип и фильтры','filters'),b('Сбросить фильтры','reset')],
           [b('Задачи','nav.tasks'),b('Настройки','nav.settings'),b('Файлы','nav.files')],[b('← К результатам','results')]]),[]
    if view=='results':
        pages=max(1,(len(visible)+PAGE_SIZE-1)//PAGE_SIZE);state['page']=max(0,min(state['page'],pages-1));start=state['page']*PAGE_SIZE
        page=visible[start:start+PAGE_SIZE];refs=[]
        lines=['<b>🔍 Результаты поиска</b>','Запрос: '+escape(state['query']),'Режим: '+MODES[state['mode']],f'Найдено: {len(visible)} · Страница: {state["page"]+1}/{pages}']
        selectors=[]
        for number,(reference,source) in enumerate(page,1):
            refs.append(source);data=source['data']
            lines.extend(['\n<b>'+str(number)+'. '+escape(search.archive.author(data))+'</b>',clock(data['sent_at'],zone),
              quote(escape(excerpt(data.get('message_text') or source.get('transcript') or data.get('file_name') or '',[]))),escape(reference['reason'])])
            # Версия, а не индекс заново сжатого visible: удаление результата №1
            # не переназначает кнопку №2 на бывший результат №3.
            selectors.append(b(str(number),'pick.'+str(reference['version'])))
        if not page:lines.append('\nПо этому запросу релевантных сообщений не найдено. Попробуй уточнить формулировку или выбрать другой режим поиска.')
        status=state.get('status') or {}
        if status.get('state')!='READY':lines.append('Индекс: '+escape(status.get('state','PARTIAL'))+'. Проверена только доступная часть архива.')
        if status.get('lexical_window_partial'):lines.append('По словам проверено окно до 1500 версий; полный прежний exact-поиск доступен через /search --exact запрос.')
        keys=[selectors] if selectors else [];nav=[]
        if state['page']:nav.append(b('← Назад','prev'))
        nav.append(b(f'{state["page"]+1}/{pages}','noop'))
        if state['page']+1<pages:nav.append(b('Далее →','next'))
        keys.extend([nav,[b('⚙️ Поиск и фильтры','search_settings')],[b('🔍 Новый запрос','input'),b('Завершить','stop')],
                     [b('Задачи','nav.tasks'),b('Настройки','nav.settings'),b('Файлы','nav.files')]])
        return Card('\n'.join(lines),keys),refs
    selected=state.get('selected') or {}
    found=next(((i,ref,source) for i,(ref,source) in enumerate(visible) if ref==selected),None)
    if not found:return Card('Выбранный результат изменился или больше недоступен. Повтори поиск.',[[b('📋 К результатам','results'),b('Новый запрос','input')]]),[]
    position,reference,source=found;data=source['data'];variant=state.get('detail_mode','message');refs=[source]
    lines=[f'<b>🔎 Результат {position+1} из {len(visible)}</b>',escaped_clip(search.archive.author(data),120),clock(data['sent_at'],zone),
           'Чат: '+escaped_clip(data.get('chat_title') or 'Разрешённый личный диалог',120)]
    if variant in ('history','transcript'):
        old,refs=search.render_legacy(token,state);lines=[old.text]
    elif variant=='context':
        rows=search.store.db.execute('''SELECT latest FROM ja_messages WHERE scope=? AND retain_until>?
          AND sent_sort BETWEEN ? AND ? ORDER BY sent_sort,id LIMIT 200''',
          (bytes.fromhex(source['scope']),time.time(),data['sent_at']-3600,data['sent_at']+3600)).fetchall()
        neighbors=[]
        for (version,) in rows:
            item=search.index.read_source(version)
            if item and item['chat']==source['chat'] and item['ident']!=source['ident']:neighbors.append(item)
        neighbors.append(source);neighbors.sort(key=lambda v:(v['data']['sent_at'],v['version']))
        center=neighbors.index(source);start=max(0,min(center-2+state.get('context_shift',0),max(0,len(neighbors)-5)))
        state['context_start']=start;state['context_total']=len(neighbors)
        lines=[f'<b>💬 Контекст результата №{position+1}</b>']
        for item in neighbors[start:start+5]:
            refs.append(item);d=item['data'];title=clock(d['sent_at'],zone)+' · '+escape(search.archive.author(d))
            if item['version']==source['version']:title='<b>'+title+' · Найденное сообщение</b>'
            lines.extend(['\n'+title,quote(escaped_clip(d.get('message_text') or item.get('transcript') or d.get('file_name') or 'Медиа без подписи',350))])
        if len(neighbors)==1:lines.append('\nДругие доступные реплики рядом не найдены.')
    elif variant=='source':
        lines.extend(['\n<b>Архивный источник</b>',
          'Сообщение удалено в Telegram; показана разрешённая архивная копия.' if source['deleted'] else 'Показана разрешённая архивная копия.',
          quote(escaped_clip(data.get('message_text') or source.get('transcript') or data.get('file_name') or 'Медиа без подписи')),
          'Доступной прямой ссылки Telegram для этого личного сообщения нет.'])
    else:
        lines.extend(['\n<b>Сообщение</b>',quote(escaped_clip(data.get('message_text') or source.get('transcript') or data.get('file_name') or 'Медиа без подписи')),
                      '\nТип совпадения: '+escape(reference['reason'])])
    keys=[]
    if variant=='context':
        nav=[]
        if state['context_start']>0:nav.append(b('⬆️ Ранее','context.prev'))
        if state['context_start']+5<state['context_total']:nav.append(b('⬇️ Позже','context.next'))
        if nav:keys.append(nav)
        keys.extend([[b('🔗 Источник','detail.source')],[b('↩ К сообщению','detail.message')]])
    else:
        keys.append([b('💬 Контекст','detail.context'),b('🔗 Источник','detail.source')])
        extras=[b('История','detail.history')]
        if source.get('transcript'):extras.append(b('Расшифровка','detail.transcript'))
        keys.append(extras)
        if source['availability']=='stored' and data.get('media_type'):keys.append([b('Открыть вложение','download')])
    nav=[]
    if position:nav.append(b('← Предыдущий','detail.prev'))
    if position+1<len(visible):nav.append(b('Следующий →','detail.next'))
    if nav:keys.append(nav)
    keys.append([b('📋 К результатам','results')])
    keys.append([b('Задачи','nav.tasks'),b('Настройки','nav.settings'),b('Файлы','nav.files')])
    return Card('\n'.join(lines),keys),refs
