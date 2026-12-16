"""Native Telegram view models and renderers, independent of transport and storage."""
from dataclasses import dataclass
from html import escape
from datetime import datetime
from zoneinfo import ZoneInfo
from journal_diff import atoms, compare, markup, paginate, units
from journal_icons import heading

MODES = ('detailed', 'inline', 'compact')
ASSIGNEE_LABELS = {'owner':'владелец профиля','joint':'вместе','peer':'собеседник','counterpart':'собеседник'}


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
    # Source formatting is retained; diff operations never become display markup.
    left, right = atoms(before, oe), atoms(after, ne)
    author = escape(new.get('sender_name') or 'Автор неизвестен')
    if new.get('sender_username'): author += ' · @' + escape(new['sender_username'])
    head = heading('edit','Сообщение изменено') + '\n' + author
    a, b = paginate(left), paginate(right); pages = max(len(a), len(b))
    page = max(0, min(page, pages - 1))
    first = markup(a[page]) if page < len(a) else '[Эта часть закончилась]'
    second = markup(b[page]) if page < len(b) else '[Эта часть закончилась]'
    text = head + '\n\n<b>Было · ' + clock(new.get('sent_at'), zone) + '</b>\n' + quote(first)
    text += '\n<b>Стало · ' + clock(new.get('edited_at'), zone) + '</b>\n' + quote(second)
    if not old: text += '\nПредыдущая версия недоступна'
    if old and 'text_entities' not in old:text += '\nФормат прежней версии не сохранён.'
    if pages > 1: text += f' · часть {page + 1}/{pages}'
    return Card(text, [], pages, page)


def deletion_card(data, observed, *, page=0, zone='Europe/Moscow', content=None):
    author = (data or {}).get('sender_name') or 'Автор неизвестен'
    if data and data.get('sender_username'): author += ' · @' + data['sender_username']
    body = content(data) if content else (data or {}).get('message_text') or 'Копии нет: сообщение не поступило в архив.'
    chunks = paginate(atoms(body), 2400); page = max(0, min(page, len(chunks)-1))
    text = heading('delete','Удалённое сообщение') + '\n' + escape(author) + '\n\n' + quote(markup(chunks[page]))
    text += '\nОтправлено: ' + clock((data or {}).get('sent_at'), zone)
    text += '\nУдаление зарегистрировано: ' + clock(observed, zone)
    if len(chunks) > 1: text += f' · часть {page+1}/{len(chunks)}'
    return Card(text, [], len(chunks), page)


def task_notification(item, prefix, labels):
    source = item.get('source_name') or 'Диалог'
    if item.get('source_type') == 'voice':
        source += ' · голосовое'
    title, *details = prefix.splitlines()
    when = (item.get('temporal') or {}).get('label') or 'не указан'
    lines = [title, item['body']]
    if details:
        lines.extend(details)
    lines.append('Срок: ' + when)
    if item.get('category'):
        lines.append('Категория: ' + str(item['category']))
    executor = item.get('executor') or {
        'owner': 'OWNER', 'peer': 'COUNTERPART', 'joint': 'JOINT',
        'third_party': 'THIRD_PARTY',
    }.get(item.get('assignee'), 'UNKNOWN')
    # The default owner line is noise and was explicitly removed in 2.5.6.
    if executor != 'OWNER':
        label = {
            'COUNTERPART': 'собеседник', 'JOINT': 'вместе',
            'THIRD_PARTY': 'третье лицо', 'UNKNOWN': 'уточняется',
        }.get(executor, 'уточняется')
        lines.append('Исполнитель: ' + label)
    lines.append('Источник: ' + source)
    return '\n'.join(lines)


def _due_group(item, now, zone):
    due = item.get('due')
    if not due:
        return 'NO_DEADLINE'
    local = datetime.fromtimestamp(due, ZoneInfo(zone))
    today = datetime.fromtimestamp(now, ZoneInfo(zone)).date()
    delta = (local.date() - today).days
    if due < now:
        return 'OVERDUE'
    if delta == 0:
        return 'TODAY'
    if delta == 1:
        return 'TOMORROW'
    if 1 < delta <= 7:
        return 'WEEK'
    return 'LATER'


def task_manager(items, *, view='all', page=0, selected=None, zone='Europe/Moscow', now=0, callback=lambda a: a):
    from morning_briefing import effective_due
    items = [{**item, 'due': effective_due(item)} for item in items]
    today = datetime.fromtimestamp(now, ZoneInfo(zone)).date()
    is_today = lambda i: bool(i.get('due')) and datetime.fromtimestamp(i['due'], ZoneInfo(zone)).date() == today
    active = [i for i in items if i['status'] in ('PENDING', 'SCHEDULED', 'NEEDS_CONFIRMATION')]
    counts = f"Активных: {len(active)} · Сегодня: {sum(map(is_today, active))} · Просрочено: {sum(bool(i.get('due')) and i['due'] < now for i in active)}"
    if view == 'today':
        filtered = [i for i in active if is_today(i)]
    elif view == 'overdue':
        filtered = [i for i in active if i.get('due') and i['due'] < now]
    elif view == 'scheduled':
        filtered = [i for i in active if i.get('due')]
    else:
        filtered = list(active)
    filtered.sort(key=lambda i: (i.get('due') or float('inf'), i['created_at'], i['id']))
    pages = max(1, (len(filtered) + 4) // 5)
    page = max(0, min(page, pages - 1))
    lines = ['<b>📋 Мои задачи</b>', counts]
    keys = []
    if view == 'summary':
        lines += [
            '\nБез срока: ' + str(sum(not i.get('due') for i in active)),
            'Ожидают подтверждения: ' + str(sum(i['status'] == 'NEEDS_CONFIRMATION' for i in active)),
        ]
    else:
        group_titles = {
            'OVERDUE': '🔴 Просрочено', 'TODAY': '📌 Сегодня', 'TOMORROW': '📆 Завтра',
            'WEEK': '📅 На неделе', 'LATER': '📅 Позже', 'NO_DEADLINE': '📝 Без срока',
        }
        visible = filtered[page * 5:page * 5 + 5]
        current_group = None
        for index, item in enumerate(visible, page * 5 + 1):
            group = _due_group(item, now, zone)
            if group != current_group:
                lines.append('\n<b>' + group_titles.get(group, group) + '</b>')
                current_group = group
            symbol = {'high': '🔴', 'normal': '🟡', 'low': '🟢'}.get(item.get('priority', 'normal'), '🟡')
            title = item['body'][:180]
            if len(item['body']) > 180:
                title += '… (раскрыть)'
            meta = []
            if item.get('due') and item['due'] < now:
                meta.append('Просрочено')
            meta.append(clock(item['due'], zone) if item.get('due') else 'Срок не указан')
            if item.get('category'):
                meta.append(str(item['category']))
            if item['status'] == 'NEEDS_CONFIRMATION':
                meta.append('ожидает подтверждения')
            lines += [
                '\n' + symbol + ' <b>' + escape(title) + '</b>',
                ' · '.join(escape(str(v)) for v in meta),
                'Источник: ' + escape(item.get('source_name') or 'Диалог')
                + (' · голосовое' if item.get('source_type') == 'voice' else ''),
            ]
            keys.append([button(('Свернуть' if selected == item['id'] else 'Подробнее') + f' · {index}',
                                callback('select.' + item['id']))])
            if selected == item['id']:
                lines += [quote(escape(item['body']))]
                if item.get('category'):
                    lines.append('Категория: ' + escape(str(item['category'])))
                executor = item.get('executor') or {
                    'owner': 'OWNER', 'peer': 'COUNTERPART', 'joint': 'JOINT',
                    'third_party': 'THIRD_PARTY',
                }.get(item.get('assignee'), 'UNKNOWN')
                if executor != 'OWNER':
                    lines.append('Исполнитель: ' + escape({
                        'COUNTERPART': 'собеседник', 'JOINT': 'вместе',
                        'THIRD_PARTY': 'третье лицо', 'UNKNOWN': 'уточняется',
                    }.get(executor, 'уточняется')))
                lines += ['Часовой пояс: ' + escape(item.get('timezone', zone)),
                          'Источник: ' + escape(item.get('source_type', 'text'))]
                rev = str(item['revision'])
                ident = item['id']
                if item['status'] == 'NEEDS_CONFIRMATION':
                    primary = [('confirm', 'Подтвердить'), ('false_positive', 'Это не задача')]
                else:
                    primary = [('done', 'Выполнено'), ('edit', 'Изменить')]
                for start in range(0, len(primary), 2):
                    keys.append([button(label, callback(action + '.' + ident + '.' + rev))
                                 for action, label in primary[start:start + 2]])
                secondary = [('snooze', 'Отложить'), ('cancel', 'Отменить'),
                             ('due', 'Изменить срок'), ('correct', 'Верно')]
                for start in range(0, len(secondary), 2):
                    keys.append([button(label, callback(action + '.' + ident + '.' + rev))
                                 for action, label in secondary[start:start + 2]])
                if item['status'] == 'NEEDS_CONFIRMATION':
                    keys.append([button('Это не задача', callback('false_positive.' + ident + '.' + rev))])
                else:
                    keys.append([button('Это не задача', callback('false_positive.' + ident + '.' + rev))])
        if not filtered:
            lines.append('\nПока нет задач.')
        if pages > 1:
            keys.append([
                button('‹', callback('page.' + str(max(0, page - 1)))),
                button(f'{page + 1}/{pages}', callback('page.' + str(page))),
                button('›', callback('page.' + str(min(pages - 1, page + 1)))),
            ])
    keys += [
        [button('Очистить все задачи', callback('clear.ask'))],
        [button('На сегодня', callback('view.today')), button('Все задачи', callback('view.all'))],
        [button('Сводка', callback('view.summary')), button('Поиск', callback('nav.search'))],
        [button('Массовые действия', callback('bulk.open')), button('Помощник очистки', callback('cleanup.open'))],
        [button('Файлы', callback('nav.files')), button('Настройки', callback('nav.settings'))],
    ]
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
