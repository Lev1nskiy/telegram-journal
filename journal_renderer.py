"""Native Telegram view models and renderers, independent of transport and storage."""
from dataclasses import dataclass
from html import escape
from datetime import datetime
from zoneinfo import ZoneInfo
from journal_diff import atoms, compare, markup, paginate, units

MODES = ('detailed', 'inline', 'compact')


@dataclass(frozen=True)
class Card:
    text: str
    keyboard: list
    pages: int = 1
    page: int = 0


def button(label, data):
    if len(data.encode()) > 64: raise ValueError('callback_data exceeds 64 bytes')
    return {'text': label, 'callback_data': data}


def clock(stamp, zone='Europe/Moscow'):
    return datetime.fromtimestamp(stamp, ZoneInfo(zone)).strftime('%d.%m %H:%M:%S') if stamp else 'неизвестно'


def quote(value):
    return '<blockquote expandable>' + value + '</blockquote>'


def content_entities(item, body):
    text=(item or {}).get('message_text')
    if not text or text not in body:return []
    offset=units(body[:body.index(text)])
    return [dict(e,offset=e['offset']+offset) for e in item.get('text_entities',[])]


def edit_card(old, new, *, mode='detailed', page=0, zone='Europe/Moscow', content=None):
    body = content or (lambda item: item.get('message_text') or '[Пустое сообщение]')
    before = body(old) if old else '[Предыдущая версия не получена]'
    after = body(new)
    # Entity offsets are applicable only to the actual text, not media type/status prefixes.
    oe = content_entities(old,before)
    ne = content_entities(new,after)
    if old and 'text_entities' not in old:
        oe=[];ne=[]
    left, right, inline, changes = compare(before, after, oe, ne) if old else (atoms(before), atoms(after), atoms(after), 0)
    author = escape(new.get('sender_name') or 'Автор неизвестен')
    if new.get('sender_username'): author += ' · @' + escape(new['sender_username'])
    head = '<b>✏️ Сообщение изменено</b>\n' + author
    if mode == 'detailed':
        a, b = paginate(left), paginate(right); pages = max(len(a), len(b))
        page = max(0, min(page, pages - 1))
        first = markup(a[page]) if page < len(a) else '[Эта часть закончилась]'
        second = markup(b[page]) if page < len(b) else '[Эта часть закончилась]'
        text = head + '\n\n<b>Было · ' + clock(new.get('sent_at'), zone) + '</b>\n' + quote(first)
        text += '\n<b>Стало · ' + clock(new.get('edited_at'), zone) + '</b>\n' + quote(second)
    else:
        if mode == 'compact':
            values = []
            for sign, source, kind in (('− ', left, 'delete'), ('+ ', right, 'insert')):
                run=[]
                for value in source + [None]:
                    if value is not None and value.change==kind:run.append(value)
                    elif run:
                        values.extend(atoms(sign));values.extend(run);values.extend(atoms('\n'));run=[]
            if not values: values = atoms('Предыдущая версия недоступна.' if old is None else 'Текст не изменился.')
        else: values = inline
        chunks = paginate(values, 2400); pages = len(chunks); page = max(0, min(page, pages - 1))
        text = head + '\n\n' + quote(markup(chunks[page]))
        text += '\n' + clock(new.get('sent_at'), zone) + ' → ' + clock(new.get('edited_at'), zone)
    text += '\n' + ('Изменений: ' + str(changes) if old else 'Предыдущая версия недоступна')
    if old and 'text_entities' not in old:text += '\nФормат прежней версии не сохранён.'
    if pages > 1: text += f' · часть {page + 1}/{pages}'
    return Card(text, [], pages, page)


def deletion_card(data, observed, *, page=0, zone='Europe/Moscow', content=None):
    author = (data or {}).get('sender_name') or 'Автор неизвестен'
    if data and data.get('sender_username'): author += ' · @' + data['sender_username']
    body = content(data) if content else (data or {}).get('message_text') or 'Копии нет: сообщение не поступило в архив.'
    chunks = paginate(atoms(body), 2400); page = max(0, min(page, len(chunks)-1))
    text = '<b>🗑 Удалённое сообщение</b>\n' + escape(author) + '\n\n' + quote(markup(chunks[page]))
    text += '\nОтправлено: ' + clock((data or {}).get('sent_at'), zone)
    text += '\nУдаление зарегистрировано: ' + clock(observed, zone)
    if len(chunks) > 1: text += f' · часть {page+1}/{len(chunks)}'
    return Card(text, [], len(chunks), page)


def task_notification(item, prefix, labels):
    source = item.get('source_name') or 'Диалог'
    if item.get('source_type') == 'voice': source += f" · голосовое {item.get('audio_duration', 0):.0f} с"
    return (prefix + '\n' + item['body'] + '\n\nСрок: ' + (item.get('temporal') or {}).get('label', 'не указан')
            + '\nИсточник: ' + source + '\nТип: ' + labels.get(item['intent'], item['intent'])
            + '\nЧасовой пояс: ' + item.get('timezone', 'Europe/Moscow'))


def task_manager(items, *, view='all', page=0, selected=None, zone='Europe/Moscow', now=0, callback=lambda a: a):
    today = datetime.fromtimestamp(now, ZoneInfo(zone)).date()
    is_today = lambda i: bool(i.get('due')) and datetime.fromtimestamp(i['due'], ZoneInfo(zone)).date() == today
    active = [i for i in items if i['status'] in ('PENDING', 'SCHEDULED', 'NEEDS_CONFIRMATION')]
    counts = f"Активных: {len(active)} · Сегодня: {sum(map(is_today, active))} · Просрочено: {sum(bool(i.get('due')) and i['due'] < now for i in active)}"
    filtered = [i for i in active if (is_today(i) if view == 'today' else bool(i.get('due')) if view == 'scheduled' else True)]
    filtered.sort(key=lambda i: (i.get('due') or float('inf'), i['created_at'], i['id']))
    pages = max(1, (len(filtered)+4)//5); page = max(0, min(page, pages-1))
    lines = ['<b>📋 Мои задачи</b>', counts]; keys = []
    if view == 'summary':
        lines += ['\nБез срока: ' + str(sum(not i.get('due') for i in active)), 'Ожидают подтверждения: ' + str(sum(i['status'] == 'NEEDS_CONFIRMATION' for i in active))]
    else:
        for index, item in enumerate(filtered[page*5:page*5+5], page*5+1):
            symbol = {'high':'🔴','normal':'🟡','low':'🟢'}.get(item.get('priority','normal'),'🟡')
            title = item['body'][:180]
            if len(item['body']) > 180: title += '… (раскрыть)'
            lines += ['\n' + symbol + ' <b>' + escape(title) + '</b>',
                      ('Просрочено · ' if item.get('due') and item['due']<now else '') + escape(clock(item.get('due'), zone) if item.get('due') else 'Без срока') + ' · ' + escape(item.get('category') or 'Без категории'),
                      'Источник: ' + escape(item.get('source_name') or 'Диалог') + (' · голосовое' if item.get('source_type')=='voice' else '')]
            keys.append([button(('Свернуть' if selected == item['id'] else 'Действия') + f' · {index}', callback('select.' + item['id']))])
            if selected == item['id']:
                lines += [quote(escape(item['body']))]
                rev = str(item['revision']); ident = item['id']
                actions = [('done', '✓ Выполнить'), ('snooze', 'Отложить'), ('edit', 'Изменить'), ('cancel', 'Отменить')]
                if item['status'] == 'NEEDS_CONFIRMATION': actions.insert(0, ('confirm', 'Подтвердить'))
                for start in range(0, len(actions), 2):
                    keys.append([button(label, callback(action + '.' + ident + '.' + rev)) for action, label in actions[start:start+2]])
        if not filtered: lines.append('\nПока нет задач.')
        if pages > 1:
            keys.append([button('‹', callback('page.'+str(max(0,page-1)))), button(f'{page+1}/{pages}', callback('page.'+str(page))), button('›', callback('page.'+str(min(pages-1,page+1))))])
    keys += [[button('На сегодня', callback('view.today')), button('Все задачи', callback('view.all'))],
             [button('Сводка', callback('view.summary')), button('Поиск', callback('nav.search'))],
             [button('Файлы', callback('nav.files')), button('Настройки', callback('nav.settings'))]]
    return Card('\n'.join(lines), keys, pages, page)


def notification_pages(title, author, mid, *, details=(), quotes=(), fmt_time=clock, message_chars=3900):
    """Compatibility view for existing Search/File/Export callers; shared escaping/quotes."""
    header = f"<b>{title}</b>\n{escape(author)}"
    parts = [(header, len(title) + 1 + len(author))]
    if details:
        lines = "\n".join(f"{label} · {fmt_time(stamp)}" for label, stamp in details)
        parts.append((escape(lines), len(lines)))
    for label, body in quotes:
        body = body if body.strip() else "[Пустое сообщение]"
        # Keep each blockquote complete after splitting, including escaped text.
        for start in range(0, len(body), 1700):
            chunk = body[start:start + 1700]
            tag = label + (" · продолжение" if start and label else "")
            lead = f"<b>{escape(tag)}</b>\n" if tag else ""
            parts.append((f"{lead}<blockquote>{escape(chunk)}</blockquote>",
                          len(tag) + bool(tag) + len(chunk)))
    footer = f"№{mid} · МСК"
    parts.append((footer, len(footer)))
    rendered = []
    packet = []
    length = 0
    for markup, size in parts:
        if packet and length + 2 + size > message_chars:
            rendered.append("\n\n".join(packet))
            packet.clear()
            length = 0
        length += size + (2 if packet else 0)
        packet.append(markup)
    rendered.append("\n\n".join(packet))
    return rendered
