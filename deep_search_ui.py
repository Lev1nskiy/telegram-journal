"""Компактный master/detail над неизменным поисковым снимком Deep Search V2."""
from html import escape
import time
from archive_search import PAGE_SIZE,excerpt
from journal_renderer import Card,button,clock,quote
from journal_icons import heading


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
        return Card(heading('settings','Настройки поиска')+'\nРежим: '+MODES[state['mode']]+f'\nАктивных фильтров: {active}',
          [[b('🔎 Гибридный','mode.hybrid'),b('🧠 По смыслу','mode.semantic')],[b('🎯 Точный','mode.exact')],
           [b('📅 Период','period'),b('💬 Чат','chats')],[b('📎 Тип и фильтры','filters'),b('Сбросить фильтры','reset')],
           [b('Задачи','nav.tasks'),b('Настройки','nav.settings'),b('Файлы','nav.files')],[b('← К результатам','results')]]),[]
    if view=='results':
        pages=max(1,(len(visible)+PAGE_SIZE-1)//PAGE_SIZE);state['page']=max(0,min(state['page'],pages-1));start=state['page']*PAGE_SIZE
        page=visible[start:start+PAGE_SIZE];refs=[]
        lines=[heading('search','Результаты поиска'),'Запрос: '+escape(state['query']),'Режим: '+MODES[state['mode']],f'Найдено: {len(visible)} · Страница: {state["page"]+1}/{pages}']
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
    voice_nav=[]
    if variant=='transcript' and source.get('transcript'):
        from voice_intelligence import pages as transcript_pages
        chunks=transcript_pages(source['transcript'])
        idx=max(0,min(state.get('voice_page',0),len(chunks)-1))
        lines.extend([f'<b>Расшифровка · {idx+1}/{len(chunks)}</b>',quote(chunks[idx])])
        if idx:voice_nav.append(b('← Текст',f'voice.{idx-1}'))
        if idx+1<len(chunks):voice_nav.append(b('Текст →',f'voice.{idx+1}'))
        voice_nav.append(b('Кратко','detail.message'))
    elif variant=='message' and source.get('transcript'):
        from voice_intelligence import summarize,previous_voice
        lines.extend(['<b>Голосовое · кратко</b>',quote(escaped_clip(summarize(source['transcript'],source.get('asr_quality')),1550))])
        lines.append('Речь распознана автоматически. Проверь отрицания и сроки по записи.')
        parent=previous_voice(search,source)
        if parent:
            refs.append(parent)
            lines.extend(['<b>В ответ на голосовое</b>',quote(escaped_clip(summarize(parent['transcript']),460))])
    elif variant in ('history','transcript'):
        old,refs=search.render_legacy(token,state);lines=[old.text]
    elif variant=='context':
        from dialogue_state import reply_or_topic_score
        from intelligence_context import words
        from search_relevance_v3 import reply_chain
        now=time.time()
        ancestors=reply_chain(search.index,source,now)
        reply_versions={item['version'] for item in ancestors}
        source_words=words(source['semantic_text'])
        rows=search.store.db.execute('''SELECT latest FROM ja_messages WHERE scope=? AND retain_until>?
          AND sent_sort BETWEEN ? AND ? ORDER BY ABS(sent_sort-?),id LIMIT 48''',
          (bytes.fromhex(source['scope']),now,data['sent_at']-3600,data['sent_at']+3600,data['sent_at'])).fetchall()
        neighbors={item['ident']:item for item in ancestors}
        for (version,) in rows:
            item=search.index.read_source(version,now)
            if (not item or item['chat']!=source['chat'] or item['ident']==source['ident']
                    or item['data']['business_connection_id']!=data['business_connection_id']):continue
            same_topic=len(source_words & words(item['semantic_text']))
            explicit=(version in reply_versions or item['data'].get('reply_to_message_id')==data['message_id'])
            if reply_or_topic_score(explicit=explicit,overlap=same_topic,age=abs(item['data']['sent_at']-data['sent_at'])) is not None:
                neighbors[item['ident']]=item
        neighbors=sorted([*neighbors.values(),source],key=lambda v:(v['data']['sent_at'],v['version']))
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
    keys=[voice_nav] if voice_nav else []
    if variant=='context':
        nav=[]
        if state['context_start']>0:nav.append(b('⬆️ Ранее','context.prev'))
        if state['context_start']+5<state['context_total']:nav.append(b('⬇️ Позже','context.next'))
        if nav:keys.append(nav)
        keys.extend([[b('🔗 Источник','detail.source')],[b('↩ К сообщению','detail.message')]])
    else:
        keys.append([b('💬 Контекст','detail.context'),b('🔗 Источник','detail.source')])
        extras=[b('История','detail.history')]
        if source.get('transcript') and variant!='transcript':extras.append(b('Расшифровка','detail.transcript'))
        keys.append(extras)
        if source['availability']=='stored' and data.get('media_type'):keys.append([b('Открыть вложение','download')])
        elif data.get('media_type') and source['availability'] != 'restricted':
            lines.append(escape(search.archive.content(dict(data, message_text='', content_availability=source['availability']))))
    nav=[]
    if position:nav.append(b('← Предыдущий','detail.prev'))
    if position+1<len(visible):nav.append(b('Следующий →','detail.next'))
    if nav:keys.append(nav)
    keys.append([b('📋 К результатам','results')])
    keys.append([b('Задачи','nav.tasks'),b('Настройки','nav.settings'),b('Файлы','nav.files')])
    return Card('\n'.join(lines),keys),refs
