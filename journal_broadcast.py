"""Durable, admin-only project announcements. No Business-chat sends or paid fallback.

The central DB belongs to the runtime event loop; profile facts are obtained via
its existing workers. Ambiguous network outcomes never retry automatically.
"""
from runtime_safety import admin_event
import asyncio
from copy import deepcopy
from html import escape
import os
import re
import secrets
import time
from urllib.parse import urlsplit
from broadcast_audience import CATEGORIES, preferences, profile_facts, BroadcastAudienceRegistry, delivery_result

TERMINAL = {'CANCELLED','COMPLETED','PARTIAL','FAILED','COMPLETED_WITH_ZERO_RECIPIENTS'}
MAX_RECIPIENTS = 10000
COLLAPSE_CHARS = 450
COLLAPSE_LINES = 6
TEASER_CHARS = 320
TEASER_LINES = 4
_FORMAT_ONLY_ENTITIES = {'bold', 'italic', 'underline', 'strikethrough', 'spoiler', 'code', 'pre', 'blockquote', 'expandable_blockquote'}


def configured_admins(value=None):
    value=os.environ.get('JOURNAL_BROADCAST_ADMINS','') if value is None else value
    return frozenset(int(v) for v in value.split(',') if re.fullmatch(r'[1-9]\d{0,15}',v.strip()) for v in [v.strip()])


BROADCAST_ENTITIES = {
    'bold', 'italic', 'underline', 'strikethrough', 'spoiler', 'code', 'pre',
    'text_link', 'text_mention', 'blockquote', 'expandable_blockquote',
    'custom_emoji', 'mention', 'hashtag', 'cashtag', 'bot_command', 'url',
    'email', 'phone_number',
}


def preserve_entities(value, text):
    """Сохраняет форматирование Telegram и Custom Emoji с проверкой UTF-16 координат."""
    from journal_diff import units
    if not isinstance(text, str):
        text = ''
    boundaries = {0}
    pos = 0
    for char in text:
        pos += units(char)
        boundaries.add(pos)
    result = []
    for item in value if isinstance(value, list) else []:
        if not isinstance(item, dict):
            continue
        kind = item.get('type')
        if kind not in BROADCAST_ENTITIES:
            continue
        start, length = item.get('offset'), item.get('length')
        if type(start) is not int or type(length) is not int or start < 0 or length <= 0:
            continue
        if start not in boundaries or start + length not in boundaries:
            continue
        row = {'type': kind, 'offset': start, 'length': length}
        if kind == 'text_link':
            url = item.get('url', '')
            if not isinstance(url, str) or len(url) > 2048 or not re.match(r'(?i)^(https?://|mailto:|tg://)', url):
                continue
            row['url'] = url
        elif kind == 'pre':
            language = item.get('language')
            if isinstance(language, str) and 0 < len(language) <= 32 and re.fullmatch(r'[A-Za-z0-9_+.-]+', language):
                row['language'] = language
        elif kind == 'custom_emoji':
            custom_id = item.get('custom_emoji_id')
            if not isinstance(custom_id, str) or not re.fullmatch(r'[0-9]{1,32}', custom_id):
                continue
            row['custom_emoji_id'] = custom_id
        elif kind == 'text_mention':
            user = item.get('user')
            if isinstance(user, dict) and type(user.get('id')) is int:
                clean_user = {'id': user['id'], 'is_bot': bool(user.get('is_bot', False)),
                              'first_name': str(user.get('first_name', ''))[:128]}
                if isinstance(user.get('last_name'), str):
                    clean_user['last_name'] = user['last_name'][:128]
                if isinstance(user.get('username'), str):
                    clean_user['username'] = user['username'][:64]
                row['user'] = clean_user
            else:
                continue
        result.append(row)
        if len(result) == 100:
            break
    return result


def payload_from(message):
    """Accept the administrator's supplied content; never forward an archive or file URL."""
    from journal_diff import units
    result={};method='sendMessage';text=message.get('text')
    if isinstance(text,str) and 0<len(text) and units(text)<=4096:
        result={'text':text};source='entities'
    else:
        for medium in ('photo','video','document'):
            attachment=message.get(medium)
            if medium=='photo' and isinstance(attachment,list) and attachment:attachment=attachment[-1]
            if isinstance(attachment,dict) and isinstance(attachment.get('file_id'),str):
                method={'photo':'sendPhoto','video':'sendVideo','document':'sendDocument'}[medium]
                result={medium:attachment['file_id']};break
        if not result:raise ValueError('Нужен текст, фото, видео или документ.')
        text=message.get('caption') or ''
        if not isinstance(text,str):text=''
        if units(text)>1024:raise ValueError('Подпись должна быть не длиннее 1024 символов Telegram.')
        if text:result['caption']=text
        source='caption_entities'
    clean=preserve_entities(message.get(source) or [],text)
    if clean:result['entities' if method=='sendMessage' else 'caption_entities']=clean
    return method,result


def _url_rows(payload):
    rows = ((payload or {}).get('reply_markup') or {}).get('inline_keyboard') or []
    return [deepcopy(row) for row in rows
            if not any(isinstance(btn, dict) and str(btn.get('callback_data', '')).startswith('jbp:') for btn in row)]


def attach_post_views(ident, short_payload, full_payload, *, initial='short'):
    """Создаёт короткий и полный варианты рассылки с кнопкой Подробнее/Свернуть."""
    if full_payload is None:
        return deepcopy(short_payload), None
    url_rows = _url_rows(full_payload) or _url_rows(short_payload)
    short_view = deepcopy(short_payload)
    full_view = deepcopy(full_payload)
    short_view['reply_markup'] = {'inline_keyboard': [[{'text': 'Подробнее', 'callback_data': f'jbp:{ident}:full'}]] + url_rows}
    full_view['reply_markup'] = {'inline_keyboard': [[{'text': 'Свернуть', 'callback_data': f'jbp:{ident}:short'}]] + url_rows}
    post_views = {'short': short_view, 'full': full_view}
    return deepcopy(post_views[initial]), post_views


def is_large_text_post(text):
    if not isinstance(text, str) or not text:
        return False
    from journal_diff import units
    non_empty_lines = sum(1 for line in text.splitlines() if line.strip())
    return units(text) > COLLAPSE_CHARS or non_empty_lines > COLLAPSE_LINES


def _slice_by_units(text, limit):
    from journal_diff import units
    pos = 0
    end_idx = 0
    for idx, ch in enumerate(text):
        step = units(ch)
        if pos + step > limit:
            break
        pos += step
        end_idx = idx + 1
    return text[:end_idx]


def _trim_text_for_teaser(text):
    from journal_diff import units
    lines = text.splitlines(keepends=True)
    pos = 0
    non_empty = 0
    cut_idx = 0
    for line in lines:
        stripped = line.strip()
        next_non_empty = non_empty + (1 if stripped else 0)
        if next_non_empty > TEASER_LINES:
            break
        line_units = units(line.rstrip('\r\n'))
        if pos + line_units > TEASER_CHARS:
            if non_empty == 0 or pos < 160:
                part = _slice_by_units(line, TEASER_CHARS - pos)
                ws = max(part.rfind(' '), part.rfind('\t'))
                if ws >= len(part) // 2:
                    part = part[:ws]
                cut_idx += len(part)
            break
        cut_idx += len(line)
        pos += units(line)
        non_empty = next_non_empty
    return text[:cut_idx].rstrip()


def _slice_entities(entities, max_units):
    sliced = []
    for item in entities or []:
        offset, length = item['offset'], item['length']
        if offset >= max_units:
            continue
        if offset + length <= max_units:
            sliced.append(dict(item))
        elif item.get('type') in _FORMAT_ONLY_ENTITIES and max_units - offset > 0:
            row = dict(item)
            row['length'] = max_units - offset
            sliced.append(row)
    return sliced


def collapse_manual_post(ident, payload):
    text = payload.get('text') or ''
    if not is_large_text_post(text):
        return payload, None
    from journal_diff import units
    import regex
    teaser = _trim_text_for_teaser(text)
    cut = units(teaser)
    for span in sorted(payload.get('entities',[]),key=lambda e:-e['offset']):
        if span['type'] not in _FORMAT_ONLY_ENTITIES and span['offset'] < cut < span['offset']+span['length']:
            cut=span['offset']
    total=0
    end=0
    for part in regex.finditer(r'\X',text):
        total+=units(part.group())
        if total>cut:break
        end=part.end()
    teaser=text[:end].rstrip()
    if not teaser or units(text) - units(teaser) < 40:
        return payload, None
    footer = 'Нажмите «Подробнее», чтобы прочитать целиком.'
    prefix = teaser + '…\n\n'
    if payload.get('parse_mode') == 'HTML':
        short_payload = {'text': prefix + '<i>' + footer + '</i>', 'parse_mode': 'HTML'}
    else:
        short_payload = {'text': prefix + footer}
        entities = _slice_entities(payload.get('entities'), units(teaser)) if payload.get('entities') else []
        if len(entities) < 100:
            entities.append({'type': 'italic', 'offset': units(prefix), 'length': units(footer)})
        if entities:
            short_payload['entities'] = entities
    return attach_post_views(ident, short_payload, payload, initial='short')


class BroadcastManager:
    def __init__(self,runtime,admins=None):
        self.runtime=runtime;self.store=runtime.central;self.db=runtime.db
        self.admins=configured_admins() if admins is None else frozenset(admins)
        self.task=None;self.next_send=0.;self.round_robin=''
        self.audience=BroadcastAudienceRegistry(runtime)
        self.db.executescript('''
          CREATE TABLE IF NOT EXISTS jb_campaigns(id TEXT PRIMARY KEY,state TEXT NOT NULL,
            due REAL NOT NULL,revision INTEGER NOT NULL,data BLOB NOT NULL,deployment TEXT UNIQUE);
          CREATE TABLE IF NOT EXISTS jb_deliveries(campaign TEXT NOT NULL,recipient INTEGER NOT NULL,
            status TEXT NOT NULL,due REAL NOT NULL DEFAULT 0,attempts INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY(campaign,recipient));
          CREATE INDEX IF NOT EXISTS jb_ready ON jb_deliveries(campaign,due,recipient)
            WHERE status IN ('PENDING','RETRY');
          CREATE INDEX IF NOT EXISTS jb_due ON jb_deliveries(status,due,campaign);
          CREATE INDEX IF NOT EXISTS jb_campaign_status ON jb_deliveries(campaign,status);
          CREATE TABLE IF NOT EXISTS jb_owners(campaign TEXT PRIMARY KEY,admin INTEGER NOT NULL);
          CREATE INDEX IF NOT EXISTS jb_owners_admin ON jb_owners(admin,campaign);
          CREATE TABLE IF NOT EXISTS jb_posts(campaign TEXT,recipient INTEGER,mid INTEGER,
            PRIMARY KEY(campaign,recipient));
          CREATE TABLE IF NOT EXISTS jb_interactions(event BLOB PRIMARY KEY,campaign TEXT NOT NULL,
            who BLOB NOT NULL,view TEXT NOT NULL);
          CREATE INDEX IF NOT EXISTS jb_event_counts ON jb_interactions(campaign,view,who);
          CREATE TABLE IF NOT EXISTS jb_recipient_rate(recipient INTEGER PRIMARY KEY,next_at REAL NOT NULL);
        ''')
        with self.db:
            for ident,blob in self.db.execute("SELECT id,data FROM jb_campaigns LEFT JOIN jb_owners ON campaign=id WHERE campaign IS NULL"):
                self.db.execute("INSERT OR IGNORE INTO jb_owners VALUES (?,?)",(ident,self.store.unpack(blob)["owner"]))
        self.toggles=set()
        existing={row[1] for row in self.db.execute('PRAGMA table_info(jb_deliveries)')}
        for name,kind in (('error','TEXT'),('http_code','INTEGER'),('updated','REAL')):
            if name not in existing:self.db.execute(f'ALTER TABLE jb_deliveries ADD COLUMN {name} {kind}')
        with self.db:
            # Crash between HTTP and commit has unknowable external outcome.
            self.db.execute("UPDATE jb_deliveries SET status='UNKNOWN_DELIVERY' WHERE status='SENDING'")
        from broadcast_automation import initialize
        from deployment_events import DeploymentInbox
        initialize(self)
        self.deployment_inbox=DeploymentInbox(self)
        self.deployment_task=None;self.next_deployment_check=0

    def admin(self,owner):
        if type(owner) is not int or owner not in self.admins:raise PermissionError('Доступ только администратору.')

    def get(self,owner,ident):
        self.admin(owner)
        row=self.db.execute('SELECT state,due,revision,data FROM jb_campaigns WHERE id=?',(ident,)).fetchone()
        if not row:raise ValueError('Кампания не найдена.')
        campaign=dict(self.store.unpack(row[3]),id=ident,state=row[0],due=row[1],revision=row[2])
        # owner=0 marks server-generated deployment announcements, which any
        # configured administrator may operate.  Manual campaigns stay bound
        # to the administrator that created them.
        if campaign.get('owner') not in (0, owner):
            raise PermissionError('Эта кнопка принадлежит другому администратору.')
        return campaign

    def save(self,campaign):
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO jb_owners VALUES (?,?)",(campaign['id'],campaign['owner']))
            self.db.execute('UPDATE jb_campaigns SET state=?,due=?,revision=?,data=? WHERE id=?',
                            (campaign['state'],campaign['due'],campaign['revision'],self.store.pack(campaign),campaign['id']))

    def create(self,owner,category='news',*,version=None):
        self.admin(owner)
        if category not in CATEGORIES:raise ValueError('Неизвестная категория.')
        if self.db.execute('SELECT count(*) FROM jb_campaigns').fetchone()[0]>=10000:
            raise ValueError('Достигнут лимит истории кампаний. Нужна отдельная проверка хранения; история не удаляется автоматически.')
        if self.db.execute("SELECT count(*) FROM jb_campaigns WHERE state='DRAFT'").fetchone()[0]>=50:
            raise ValueError('Слишком много черновиков; отмени лишние.')
        event=admin_event.get()
        if event:
            previous=self.db.execute('SELECT campaign FROM jr_admin_effects WHERE id=?',(event['id'],)).fetchone()
            if previous:return self.get(owner,previous[0])
        ident=secrets.token_hex(6)
        campaign=dict(id=ident,owner=owner,category=category,state='DRAFT',due=0,revision=0,created=time.time(),version=version)
        with self.db:
            self.db.execute("INSERT INTO jb_owners VALUES (?,?)",(ident,owner))
            self.db.execute('INSERT INTO jb_campaigns VALUES (?,?,?,?,?,NULL)',(ident,'DRAFT',0,0,self.store.pack(campaign)))
            if event:self.db.execute('INSERT INTO jr_admin_effects VALUES (?,?,?)',(event['id'],ident,event['expires']))
        return campaign

    def content(self,owner,ident,message):
        campaign=self.get(owner,ident)
        if campaign['state']!='DRAFT':raise ValueError('Кампания уже подтверждена.')
        method,payload=payload_from(message)
        if method=='sendMessage':
            payload,post_views=collapse_manual_post(ident,payload)
        else:
            post_views=None
        campaign.update(method=method,payload=payload,revision=campaign['revision']+1)
        if post_views:campaign['post_views']=post_views
        else:campaign.pop('post_views',None)
        campaign.pop('previewed',None);self.save(campaign);return campaign

    def duplicate(self,owner,ident,revision):
        """Явный ручной повтор: отдельный черновик, без изменения журнала доставки."""
        source=self.get(owner,ident)
        if source['state'] not in TERMINAL or source['revision']!=revision or not source.get('payload'):
            raise ValueError('Кампания изменилась или ещё не завершена.')
        with self.db:
            duplicate=self.create(owner,source['category'],version=source.get('version'))
            payload=deepcopy(source['payload'])
            post_views=deepcopy(source.get('post_views'))
            def _rewrite(view):
                for row in ((view or {}).get('reply_markup') or {}).get('inline_keyboard') or []:
                    for btn in row:
                        cb=btn.get('callback_data','') if isinstance(btn,dict) else ''
                        if cb.startswith(f'jbp:{ident}:'):
                            btn['callback_data']=f"jbp:{duplicate['id']}:{cb.split(':',2)[2]}"
            _rewrite(payload)
            if post_views:
                _rewrite(post_views.get('short'));_rewrite(post_views.get('full'))
                duplicate['post_views']=post_views
            duplicate.update(method=source['method'],payload=payload,manual_repeat_of=ident,
                             repeat_warning_acknowledged_by=owner,repeat_warning_at=time.time())
            self.save(duplicate)
            source.update(revision=revision+1)
            self.save(source)
        return duplicate

    def add_button(self,owner,ident,label,url):
        campaign=self.get(owner,ident);parts=urlsplit(url)
        if campaign['state']!='DRAFT' or not campaign.get('payload'):raise ValueError('Сначала добавь содержимое черновика.')
        if not 1<=len(label)<=48 or parts.scheme not in ('https','http') or not parts.netloc or parts.username or len(url)>2048:
            raise ValueError('Нужны подпись до 48 символов и HTTP(S) URL.')
        keyboard=campaign['payload'].setdefault('reply_markup',{}).setdefault('inline_keyboard',[])
        url_count=sum(1 for r in keyboard if not any(isinstance(b,dict) and str(b.get('callback_data','')).startswith('jbp:') for b in r))
        if url_count>=5:raise ValueError('До пяти URL-кнопок.')
        btn=[dict(text=label,url=url)]
        keyboard.append(btn)
        if campaign.get('post_views'):
            for name in ('short','full'):
                view=campaign['post_views'].get(name)
                if view is not None:
                    view.setdefault('reply_markup',{}).setdefault('inline_keyboard',[]).append(deepcopy(btn))
        campaign['revision']+=1;campaign.pop('previewed',None);self.save(campaign)

    async def eligible(self,owner,category,refresh=False):
        return (await self.audience.resolve(owner,category,refresh))['eligible']

    async def recipients(self,category):
        return (await self.audience.snapshot(category,limit=MAX_RECIPIENTS))['recipients']

    async def preview(self,owner,ident,*,message_id=None,preview_view=None,notice=None):
        campaign=self.get(owner,ident)
        if campaign['state']!='DRAFT' or not campaign.get('payload'):raise ValueError('Сначала добавь содержимое.')
        audience=await self.audience.snapshot(campaign['category'],limit=MAX_RECIPIENTS)
        current=self.get(owner,ident)
        if current['state']!='DRAFT' or current['revision']!=campaign['revision']:raise ValueError('Черновик изменился. Повтори предпросмотр.')
        from hashlib import sha256
        import json
        campaign['audience_digest']=sha256(json.dumps(sorted(audience['addresses'].items())).encode()).hexdigest()
        campaign.update(previewed=campaign['revision'],recipient_count=audience['eligible'],audience_summary={k:v for k,v in audience.items() if k not in ('recipients','addresses')});self.save(campaign)
        from broadcast_admin import EXCLUSION_LABELS, MODE_LABELS, _format_moscow, campaign_keyboard
        views=campaign.get('post_views') or {}
        if preview_view in ('short','full') and views.get(preview_view) is not None:
            active_view=preview_view
        elif views:
            if views.get('full') is not None and campaign['payload'].get('text')==views['full'].get('text'):
                active_view='full'
            elif views.get('short') is not None:
                active_view='short'
            else:
                active_view=None
        else:
            active_view=None
        active_payload=deepcopy(views[active_view]) if active_view else deepcopy(campaign['payload'])
        subtitle=CATEGORIES[campaign['category']]
        if campaign.get('version'):
            subtitle+=' · '+escape(str(campaign['version']))
        if campaign.get('generated') and campaign.get('announcement_mode') in MODE_LABELS:
            subtitle+=' · '+MODE_LABELS[campaign['announcement_mode']]
        url_labels=[
            str(b.get('text',''))
            for row in ((campaign['payload'].get('reply_markup') or {}).get('inline_keyboard') or [])
            for b in row
            if isinstance(b,dict) and b.get('url')
        ]
        exclusions=[f"• {EXCLUSION_LABELS.get(k,escape(k))}: {v}" for k,v in audience['excluded'].items() if v]
        def _control_blocks(include_post=False):
            lines=[f"📢 <b>Предпросмотр</b> · <code>{ident}</code>",subtitle]
            if campaign.get('due'):
                lines.append('🕓 Запланировано: <b>'+_format_moscow(campaign['due'])+'</b>')
            if include_post:
                post_text=active_payload['text'] if active_payload.get('parse_mode')=='HTML' else escape(active_payload.get('text',''))
                lines+=['',post_text]
            aud_lines=[
                '<blockquote><b>Аудитория</b>',
                f"Получат сейчас: <b>{audience['eligible']}</b>",
                f"Профилей: {audience['profiles']} · активных: {audience['active_profiles']}",
            ]
            if include_post and url_labels:
                aud_lines.append('URL-кнопки: '+', '.join(escape(v) for v in url_labels))
            aud_lines[-1]+='</blockquote>'
            lines+=['','\n'.join(aud_lines)]
            if exclusions:
                lines+=['','<blockquote><b>Исключены</b>\n'+'\n'.join(exclusions)+'</blockquote>']
            if notice:
                lines+=['','⚠️ <i>'+escape(notice)+'</i>']
            lines+=['','<i>Отправка начнётся только после нажатия «Подтвердить».</i>']
            return '\n'.join(lines)
        if campaign['method']=='sendMessage' and (message_id or admin_event.get()):
            if active_payload.get('entities'):
                from journal_diff import units
                footer=f"\n\nПредпросмотр · {ident} · получат {audience['eligible']}\nДо подтверждения рассылка не начнётся."
                if notice:footer+='\n'+notice
                if units(active_payload['text']+footer)<=4096:
                    payload=dict(active_payload, text=active_payload['text']+footer,
                                 reply_markup={'inline_keyboard':campaign_keyboard(self,campaign,owner,preview_view=active_view)},
                                 _journal_icon='broadcast')
                    if message_id:payload['message_id']=message_id
                    await self.enqueue(owner,'editMessageText' if message_id else 'sendMessage',payload)
                    return
            else:
                combined=_control_blocks(include_post=True)
                from journal_diff import units
                if units(re.sub(r'<[^>]+>','',combined))<=3950:
                    await self.enqueue(owner,'editMessageText' if message_id else 'sendMessage',{
                        **({'message_id':message_id} if message_id else {}),
                        'text':combined,
                        'parse_mode':'HTML',
                        'link_preview_options':{'is_disabled':True},
                        'reply_markup':{'inline_keyboard':campaign_keyboard(self,campaign,owner,preview_view=active_view)},
                        '_journal_icon':'broadcast',
                    })
                    return
        if type(message_id) is int:
            preview=deepcopy(active_payload)
            if (campaign['method']=='sendMessage' or preview.get('caption')) and not any(
                    e['type']=='custom_emoji' for e in preview.get('entities',preview.get('caption_entities',[]))):
                preview['_journal_icon']='update' if campaign['category'] in ('release','updates') else 'broadcast'
            await self.enqueue(owner,campaign['method'],preview)
            await self.enqueue(owner,'editMessageText',{
                'message_id':message_id,
                'text':_control_blocks(include_post=False),
                'parse_mode':'HTML',
                'link_preview_options':{'is_disabled':True},
                'reply_markup':{'inline_keyboard':campaign_keyboard(self,campaign,owner)},
                '_journal_icon':'broadcast',
            })
            return
        preview=deepcopy(campaign['payload'])
        if (campaign['method']=='sendMessage' or preview.get('caption')) and not any(
                    e['type']=='custom_emoji' for e in preview.get('entities',preview.get('caption_entities',[]))):
            preview['_journal_icon']='update' if campaign['category'] in ('release','updates') else 'broadcast'
        await self.enqueue(owner,campaign['method'],preview)
        await self.enqueue(owner,'sendMessage',{
            'text':_control_blocks(include_post=False),
            'parse_mode':'HTML',
            'link_preview_options':{'is_disabled':True},
            'reply_markup':{'inline_keyboard':campaign_keyboard(self,campaign,owner)},
            '_journal_icon':'broadcast',
        })

    async def confirm(self,owner,ident,revision):
        campaign=self.get(owner,ident)
        if (campaign['state']!='DRAFT' or campaign['revision']!=revision
                or campaign.get('previewed')!=revision):raise ValueError('Черновик изменился или уже подтверждён. Повтори предпросмотр.')
        audience=await self.audience.snapshot(campaign['category'],limit=MAX_RECIPIENTS)
        recipients=audience['recipients']
        from hashlib import sha256
        import json
        if campaign.get('audience_digest')!=sha256(json.dumps(sorted(audience['addresses'].items())).encode()).hexdigest():
            raise ValueError('Аудитория изменилась. Обнови предпросмотр перед подтверждением.')
        campaign=self.get(owner,ident)  # Recheck after await: cancel/edit may have happened.
        if campaign['state']!='DRAFT' or campaign['revision']!=revision:raise ValueError('Черновик изменился.')
        if self.db.execute("SELECT count(*) FROM jb_deliveries WHERE status IN ('PENDING','RETRY','SENDING')").fetchone()[0]+len(recipients)>20000:
            raise ValueError('Очередь рассылок заполнена.')
        if self.db.execute('SELECT count(*) FROM jb_deliveries').fetchone()[0]+len(recipients)>200000:
            raise ValueError('Достигнут бюджет хранения истории доставок. Требуется проверка оператором; история сохранена.')
        with self.db:
            self.db.executemany("INSERT OR IGNORE INTO jb_deliveries(campaign,recipient,status) VALUES (?,?,'PENDING')",((ident,user) for user in recipients))
            campaign.update(state='SCHEDULED' if campaign['due']>time.time() else 'RUNNING',revision=revision+1,confirmed_by=owner)
            self.save(campaign)
        self.finish_campaign(ident)
        return campaign

    def schedule(self,owner,ident,due):
        campaign=self.get(owner,ident)
        if campaign['state']!='DRAFT' or not time.time()<due<=time.time()+366*86400:raise ValueError('Укажи будущий срок в пределах года для черновика.')
        campaign.update(due=due,revision=campaign['revision']+1);campaign.pop('previewed',None);self.save(campaign)

    def cancel(self,owner,ident,revision=None):
        campaign=self.get(owner,ident)
        if revision is not None and campaign['revision']!=revision:raise ValueError('Карточка устарела.')
        if campaign['state'] in TERMINAL:return
        with self.db:
            campaign.update(state='CANCELLED',revision=campaign['revision']+1,finished=time.time());self.save(campaign)
            self.db.execute("UPDATE jb_deliveries SET status='SKIPPED' WHERE campaign=? AND status IN ('PENDING','RETRY')",(ident,))
        from broadcast_automation import request_report
        request_report(self,ident)

    def pause(self,owner,ident,revision=None):
        campaign=self.get(owner,ident)
        if revision is not None and campaign['revision']!=revision:raise ValueError('Кнопка устарела.')
        if campaign['state'] not in ('RUNNING','SCHEDULED'):raise ValueError('Можно приостановить активную или запланированную кампанию.')
        campaign.update(state='PAUSED',revision=campaign['revision']+1,paused_at=time.time());self.save(campaign)
        return campaign

    def resume(self,owner,ident,revision=None):
        campaign=self.get(owner,ident)
        if revision is not None and campaign['revision']!=revision:raise ValueError('Кнопка устарела.')
        if campaign['state']!='PAUSED':raise ValueError('Кампания не приостановлена.')
        campaign.update(state='SCHEDULED' if campaign['due']>time.time() else 'RUNNING',revision=campaign['revision']+1)
        self.save(campaign);self.finish_campaign(ident)
        return campaign

    def stats(self,owner,ident):
        campaign=self.get(owner,ident)
        counts=dict(self.db.execute('SELECT status,count(*) FROM jb_deliveries WHERE campaign=? GROUP BY status',(ident,)))
        errors=dict(self.db.execute('SELECT error,count(*) FROM jb_deliveries WHERE campaign=? AND error IS NOT NULL GROUP BY error',(ident,)))
        attempts=self.db.execute('SELECT COALESCE(sum(attempts),0) FROM jb_deliveries WHERE campaign=?',(ident,)).fetchone()[0]
        retries=self.db.execute('SELECT COALESCE(sum(CASE WHEN attempts>1 THEN attempts-1 ELSE 0 END),0) FROM jb_deliveries WHERE campaign=?',(ident,)).fetchone()[0]
        http_codes=dict(self.db.execute('SELECT http_code,count(*) FROM jb_deliveries WHERE campaign=? AND http_code IS NOT NULL GROUP BY http_code',(ident,)))
        unique,expanded,collapsed=self.db.execute("""SELECT count(DISTINCT CASE WHEN view='full' THEN who END),
            count(CASE WHEN view='full' THEN 1 END),count(CASE WHEN view='short' THEN 1 END)
            FROM jb_interactions WHERE campaign=?""",(ident,)).fetchone()
        accepted=counts.get('API_ACCEPTED',0)
        return {'unique':unique,'expanded':expanded,'collapsed':collapsed,'repeat':expanded-unique,
                'rate':100*unique/accepted if accepted else None,
                'id':ident,'state':campaign['state'],'created':campaign['created'],'due':campaign['due'],
                'started':campaign.get('started'),'finished':campaign.get('finished'),'counts':counts,'total':sum(counts.values()),
                'errors':errors,'http_codes':http_codes,'attempts':attempts,'retries':retries,'audience':campaign.get('audience_summary',{}),
                'seconds':max(0,campaign.get('finished',time.time())-campaign.get('started',campaign['created']))}

    def finish_campaign(self,ident):
        if self.db.execute("SELECT 1 FROM jb_deliveries WHERE campaign=? AND status IN ('PENDING','RETRY','SENDING') LIMIT 1",(ident,)).fetchone():return
        counts=dict(self.db.execute('SELECT status,count(*) FROM jb_deliveries WHERE campaign=? GROUP BY status',(ident,)))
        if any(counts.get(s,0) for s in ('PENDING','RETRY','SENDING')):return
        row=self.db.execute('SELECT data,state FROM jb_campaigns WHERE id=?',(ident,)).fetchone()
        if not row or row[1] in TERMINAL:return
        campaign=self.store.unpack(row[0]);campaign['state']='COMPLETED_WITH_ZERO_RECIPIENTS' if not counts or counts.get('SKIPPED')==sum(counts.values()) else 'PARTIAL' if counts.get('FAILED') or counts.get('UNKNOWN_DELIVERY') else 'COMPLETED'
        campaign['finished']=time.time();self.save(campaign)
        from broadcast_automation import request_report
        request_report(self,ident)

    async def ingest_deployment(self,verified):
        from broadcast_automation import ingest
        return await ingest(self,verified)

    async def enqueue(self,owner,method,payload):
        event=admin_event.get()
        ordinal=None
        if event:ordinal=event['reply'];event['reply']+=1
        def send(account):
            store=account.store
            with store.db:
                if event and store.get('jr_admin_reply',event['id'],ordinal):return
                outgoing=dict(payload)
                if (event and owner in self.admins and method in ('editMessageText','sendMessage')
                        and any(b.get('callback_data','').startswith(('jbc:','jbm:'))
                                for row in (payload.get('reply_markup') or {}).get('inline_keyboard',[]) for b in row)):
                    outgoing['_screen']=dict(section='broadcast',history=['start'],seen_id=event.get('seen_id'))
                store.send(method,chat_id=owner,**outgoing)
                if event:store.put(True,'jr_admin_reply',event['id'],ordinal,expires_at=int(event['expires']))
        await getattr(self.runtime,'profile_work',self.runtime.work)(owner,send)

    async def say(self,owner,text,keyboard=None):
        payload={'text':text,'_journal_icon':'broadcast'}
        if keyboard is not None:payload['reply_markup']={'inline_keyboard':keyboard}
        await self.enqueue(owner,'sendMessage',payload)

    @staticmethod
    def button(label,campaign,action):
        return {'text':label,'callback_data':f"jb:{campaign['id']}:{campaign['revision']}:{action}"}

    async def _handle_post_toggle(self,owner,query,data):
        match=re.fullmatch(r'jbp:([0-9a-f]{12}):(full|short)',data)
        message=query.get('message') if isinstance(query,dict) and isinstance(query.get('message'),dict) else {}
        msg_id=message.get('message_id')
        target=None;campaign=None
        if match and owner is not None and type(msg_id) is int:
            ident,view=match.groups()
            row=self.db.execute('SELECT data FROM jb_campaigns WHERE id=?',(ident,)).fetchone()
            if row:
                campaign=self.store.unpack(row[0])
                allowed=((owner in self.admins and campaign.get('owner') in (0,owner))
                         or self.db.execute("SELECT 1 FROM jb_deliveries WHERE campaign=? AND recipient=? AND status='API_ACCEPTED'",(ident,owner)).fetchone() is not None)
                if allowed:
                    target=(campaign.get('post_views') or {}).get(view)
        note=None
        tracked=False
        if target and campaign:
            entry=self.db.execute("SELECT mid FROM jb_posts JOIN jb_deliveries USING(campaign,recipient) WHERE campaign=? AND recipient=? AND status='API_ACCEPTED'",(ident,owner)).fetchone()
            tracked=bool(entry and entry[0]==msg_id)
            event=self.store.index(("jb_event",owner,query.get("id")))
            lock=(owner,msg_id)
            if (not query.get("id") or msg_id<=0 or (entry and not tracked)
                    or lock in self.toggles or self.db.execute("SELECT 1 FROM jb_interactions WHERE event=?",(event,)).fetchone()):
                target=None
        if target and campaign:
            self.toggles.add(lock)
            params=dict(target,chat_id=owner,message_id=msg_id)
            params.pop('_journal_icon',None)
            icons=getattr(self.runtime,'icons',None)
            try:
                if icons and icons.available:
                    async def valid():
                        return bool(self.db.execute('SELECT 1 FROM jb_campaigns WHERE id=?',(ident,)).fetchone())
                    await icons.send(self.runtime.api.call,self.runtime.bot.ApiError,'editMessageText',params,None,valid,
                                     semantic='update' if campaign.get('category') in ('release','updates') else 'broadcast')
                else:
                    await self.runtime.api.call('editMessageText',**params)
            except self.runtime.bot.ApiError as error:
                if error.code==401:raise
                if error.code!=400:self.runtime.metrics.count('broadcast_toggle_failed')
                note="Публикация не изменилась." if error.category=="message_not_modified" else "Не удалось обновить публикацию."
            else:
                if tracked:
                    with self.db:
                        self.db.execute("INSERT OR IGNORE INTO jb_interactions VALUES (?,?,?,?)",
                            (event,ident,self.store.index(("jb_recipient",ident,owner)),view))
            finally:
                self.toggles.discard(lock)
        else:
            note='Публикация недоступна.'
        if isinstance(query.get('id'),str):
            try:
                await self.runtime.api.call('answerCallbackQuery',callback_query_id=query['id'],**({'text':note} if note else {}))
            except self.runtime.bot.ApiError as error:
                if error.code==401:raise
                self.runtime.metrics.count('callback_expired')
        return True

    async def handle(self,update):
        from broadcast_admin import handle as handle_panel
        if not isinstance(update,dict):return False
        from journal_accounts import Accounts
        from journal_screen import current, NAV
        from broadcast_admin import _clear_pending_input
        q=update.get("callback_query") if isinstance(update.get("callback_query"),dict) else {}
        direct=update.get("message") if isinstance(update.get("message"),dict) else {}
        admin=Accounts.callback_sender(q,self.runtime.bot_id) if q else Accounts.private_sender(direct)
        data=q.get("data") if isinstance(q.get("data"),str) else ""
        if admin in self.admins:
            if admin_event.get() and data.startswith(("jbc:","jbm:","jx:")):
                state=await self.runtime.profile_work(admin,lambda a:current(a.store,admin,self.runtime.bot_id))
                if state.get("message_id")!=q["message"].get("message_id") or data not in state.get("buttons",[]):
                    try:
                        await self.runtime.api.call("answerCallbackQuery",callback_query_id=q["id"],text="Экран обновился. Откройте актуальное меню.")
                    except self.runtime.bot.ApiError as error:
                        if error.code==401:raise
                        self.runtime.metrics.count("callback_expired")
                    return True
                if data.startswith("jx:"):
                    _clear_pending_input(self,admin,cancel_empty_draft=True)
                    return False
            if q and not data.startswith(("jbc:","jbm:","jbp:","jb:")):return False
            if not q and direct.get("text") in ("/"+v for v in NAV):
                _clear_pending_input(self,admin,cancel_empty_draft=True)
                return False
        if await handle_panel(self,update):return True
        from journal_accounts import Accounts
        message=update.get('message') if isinstance(update.get('message'),dict) else {}
        query=update.get('callback_query') if isinstance(update.get('callback_query'),dict) else {}
        owner=Accounts.private_sender(message) if message else Accounts.callback_sender(query,self.runtime.bot_id)
        text=message.get('text') if isinstance(message.get('text'),str) else ''
        data=query.get('data') if isinstance(query.get('data'),str) else ''
        if query and data.startswith('jbp:'):
            return await self._handle_post_toggle(owner,query,data)
        command=text.split(maxsplit=1)[0] if text else ''
        commands={'/broadcast','/announce_update','/broadcast_stats','/broadcast_schedule','/broadcast_cancel','/broadcast_button','/broadcast_preview'}
        pending=self.store.get('broadcast_input',owner) if owner in self.admins else None
        if command not in commands and not data.startswith('jb:') and not pending:return False
        if owner not in self.admins:
            if owner:await self.say(owner,'Управление рассылками доступно только назначенным администраторам.')
            return True
        try:
            self.admin(owner)
            if query:
                match=re.fullmatch(r'jb:([0-9a-f]{12}):(\d+):(confirm|cancel|preview)',data)
                if not match:raise ValueError('Кнопка недоступна.')
                ident,revision,action=match.groups()
                if self.get(owner,ident)['owner']!=owner:raise PermissionError('Эта кнопка принадлежит другому администратору.')
                if action=='confirm':await self.confirm(owner,ident,int(revision));await self.say(owner,'Рассылка подтверждена. /broadcast_stats '+ident)
                elif action=='cancel':self.cancel(owner,ident,int(revision));await self.say(owner,'Рассылка отменена.')
                else:await self.preview(owner,ident)
                try:
                    await self.runtime.api.call('answerCallbackQuery',callback_query_id=query['id'])
                except self.runtime.bot.ApiError as error:
                    if error.code==401:raise
                    self.runtime.metrics.count('callback_expired')
            elif command in ('/broadcast','/announce_update'):
                category=text.split(maxsplit=1)[1].strip() if ' ' in text else 'news'
                version=None
                if command=='/announce_update':version=category;category='updates'
                campaign=self.create(owner,category,version=version)
                with self.db:self.store.put(campaign['id'],'broadcast_input',owner,expires_at=int(time.time())+1800)
                await self.say(owner,f"Черновик {campaign['id']} · {CATEGORIES[category]}\nОтправь текст, фото, видео или документ. Затем будет предпросмотр и подтверждение.\n/cancel — выйти из ввода.")
            elif pending and not command.startswith('/broadcast'):
                with self.db:self.store.forget('broadcast_input',owner)
                ident=pending['id'] if isinstance(pending,dict) else pending
                msg_id=pending.get('message_id') if isinstance(pending,dict) else None
                if text=='/cancel':
                    self.cancel(owner,ident)
                    if type(msg_id) is int:
                        from broadcast_admin import home
                        await home(self,owner,message_id=msg_id)
                    else:
                        await self.say(owner,'Черновик отменён.')
                elif text.startswith('/'):return False
                else:self.content(owner,ident,message);await self.preview(owner,ident,message_id=msg_id)
            elif command=='/broadcast_cancel':self.cancel(owner,text.split()[1]);await self.say(owner,'Кампания отменена.')
            elif command=='/broadcast_preview':await self.preview(owner,text.split()[1])
            elif command=='/broadcast_stats':
                args=text.split()
                if len(args)==1:
                    rows=self.db.execute('SELECT id,state FROM jb_campaigns ORDER BY rowid DESC LIMIT 15').fetchall()
                    await self.say(owner,'📢 Рассылки\n'+'\n'.join(f'{i} · {state}' for i,state in rows))
                else:
                    stats=self.stats(owner,args[1]);await self.say(owner,'📢 '+stats['id']+' · '+stats['state']+'\n'+str(stats['counts'])+'\nAPI_ACCEPTED означает принятие API, не прочтение.')
            elif command=='/broadcast_schedule':
                from journal_nlp import temporal
                _,ident,phrase=text.split(maxsplit=2);when=temporal(phrase,int(time.time()),'Europe/Moscow')
                if not when.due or when.precision not in ('exact','deadline'):raise ValueError('Нужен точный срок с датой и временем (МСК).')
                self.schedule(owner,ident,when.due);await self.preview(owner,ident)
            elif command=='/broadcast_button':
                _,ident,rest=text.split(maxsplit=2);label,url=rest.split('|',1)
                self.add_button(owner,ident,label.strip(),url.strip());await self.preview(owner,ident)
        except (ValueError,IndexError,PermissionError) as error:
            await self.say(owner,str(error) if not isinstance(error,IndexError) else 'Не хватает параметров команды. /broadcast_stats — список кампаний.')
        with self.db:pass
        return True

    def schedule_tick(self):
        if (not self.deployment_task or self.deployment_task.done()) and time.monotonic()>=self.next_deployment_check:
            self.next_deployment_check=time.monotonic()+2
            self.deployment_task=asyncio.create_task(self.check_deployments())
        if self.task and not self.task.done() or time.monotonic()<self.next_send:return
        self.next_send=time.monotonic()+.2  # <=5 broadcast sends/s, below shared transport limit.
        self.task=asyncio.create_task(self.safe_step())

    async def check_deployments(self):
        try:await self.deployment_inbox.step()
        except Exception as error:
            inbox=self.deployment_inbox
            reason='PERMISSION_DENIED' if isinstance(error,PermissionError) else 'PROVENANCE_REJECTED' if isinstance(error,ValueError) else 'RECEIPT_MISSING' if isinstance(error,FileNotFoundError) else 'READER_FAILED'
            inbox.status=reason;inbox.retry_at=time.monotonic()+30
            if inbox.last_error!=reason:self.runtime.metrics.count('deployment_event_read_failed');self.runtime.metrics.count('deployment_reader_'+reason)
            inbox.last_error=reason

    async def safe_step(self):
        try:await self.step()
        except Exception:self.runtime.metrics.count('broadcast_worker_failed')

    async def step(self):
        from broadcast_automation import tick
        await tick(self)
        now=time.time()
        row=None
        for direction in (">","<="):
            row=self.db.execute(f"""SELECT c.id,j.recipient,j.attempts,c.data,c.state FROM jb_campaigns c
              JOIN jb_deliveries j ON j.rowid=(SELECT d.rowid FROM jb_deliveries d INDEXED BY jb_ready
                 WHERE d.campaign=c.id AND d.status IN ('PENDING','RETRY') AND d.due<=?
                 ORDER BY d.due,d.recipient LIMIT 1)
              WHERE c.id {direction} ? AND c.state IN ('RUNNING','SCHEDULED') AND c.due<=?
              ORDER BY c.id LIMIT 1""",(now,self.round_robin,now)).fetchone()
            if row:break
        if not row:return
        ident,recipient,attempts,blob,_=row;campaign=self.store.unpack(blob);self.round_robin=ident
        cooldown=self.db.execute('SELECT next_at FROM jb_recipient_rate WHERE recipient=?',(recipient,)).fetchone()
        if cooldown and cooldown[0]>now:
            with self.db:self.db.execute('UPDATE jb_deliveries SET due=? WHERE campaign=? AND recipient=?',(cooldown[0],ident,recipient))
            return
        # Reminder/normal outbox for the recipient takes precedence.
        def busy(account):return bool(account.store.db.execute('SELECT 1 FROM queue LIMIT 1').fetchone())
        status='SKIPPED';retry_at=0;blocked=False;claimed=False;error_category=None;http_code=None;facts={}
        try:
            if await self.runtime.work(recipient,busy):
                with self.db:self.db.execute("UPDATE jb_deliveries SET due=? WHERE campaign=? AND recipient=? AND status IN ('PENDING','RETRY')",(now+1,ident,recipient))
                return
            facts=await self.audience.resolve(recipient,campaign['category'],refresh=True)
            eligible=facts['eligible']
            current=self.db.execute('SELECT state FROM jb_campaigns WHERE id=?',(ident,)).fetchone()[0]
            if current not in ('RUNNING','SCHEDULED'):return
            if eligible:
                with self.db:
                    self.db.execute("UPDATE jb_deliveries SET status='SENDING',attempts=attempts+1 WHERE campaign=? AND recipient=?",(ident,recipient))
                    self.db.execute('INSERT INTO jb_recipient_rate VALUES (?,?) ON CONFLICT(recipient) DO UPDATE SET next_at=excluded.next_at',(recipient,now+1))
                    campaign.update(state='RUNNING',started=campaign.get('started',now));self.save(campaign)
                claimed=True
                params=dict(campaign['payload'],chat_id=facts['private_chat_id'])
                icons=getattr(self.runtime,'icons',None)
                if icons and icons.available:
                    async def valid():
                        fresh=await self.audience.resolve(recipient,campaign['category'],refresh=True)
                        row=self.db.execute('SELECT state FROM jb_campaigns WHERE id=?',(ident,)).fetchone()
                        return bool(row and row[0]=='RUNNING' and fresh['eligible'] and fresh['private_chat_id']==facts['private_chat_id'])
                    receipt=await icons.send(self.runtime.api.call,self.runtime.bot.ApiError,campaign['method'],params,None,valid,
                                     semantic='update' if campaign['category'] in ('release','updates') else 'broadcast')
                else:
                    receipt=await self.runtime.api.call(campaign['method'],**params)
                status='API_ACCEPTED'
            else:error_category=facts['reason']
        except asyncio.CancelledError:
            with self.db:
                self.db.execute("UPDATE jb_deliveries SET status=?,error=?,updated=? WHERE campaign=? AND recipient=?",
                    ('UNKNOWN_DELIVERY' if claimed else 'RETRY','cancelled_after_send' if claimed else 'cancelled_before_send',time.time(),ident,recipient))
            raise
        except self.runtime.bot.ApiError as error:
            http_code=error.code;error_category=error.category
            if error.code==429 and attempts<4:
                status='RETRY';retry_at=now+max(1,error.retry,2**attempts)
            elif error.code==403:status='FAILED';blocked=error.category not in ('private_chat_unavailable','platform_restricted')
            elif error.code in (400,401,404):status='FAILED'
            elif not claimed and attempts<4:status='RETRY';retry_at=now+2**(attempts+1)
            else:status='UNKNOWN_DELIVERY' if claimed else 'FAILED'
        except Exception:
            # Includes a failed eligibility read. No content/exception text is logged.
            error_category='delivery_unknown' if claimed else 'profile_read_failed'
            if claimed:status='UNKNOWN_DELIVERY'
            elif attempts<4:status='RETRY';retry_at=now+2**(attempts+1)
            else:status='FAILED'
        with self.db:
            self.db.execute('UPDATE jb_deliveries SET status=?,due=?,error=?,http_code=?,updated=? WHERE campaign=? AND recipient=?',(status,retry_at,error_category,http_code,time.time(),ident,recipient))
            if status=='API_ACCEPTED' and isinstance(receipt,dict) and type(receipt.get("message_id")) is int and (receipt.get("chat") or {}).get("id")==recipient:
                self.db.execute("INSERT OR REPLACE INTO jb_posts VALUES (?,?,?)",(ident,recipient,receipt["message_id"]))
            if status=='RETRY' and not claimed:
                self.db.execute('UPDATE jb_deliveries SET attempts=attempts+1 WHERE campaign=? AND recipient=?',(ident,recipient))
            self.finish_campaign(ident)
        if blocked:
            def block(account):
                with account.store.db:account.store.put(True,'broadcast_blocked',recipient)
            await self.runtime.work(recipient,block)
        self.runtime.metrics.count('broadcast_'+status.lower())
        if status=='API_ACCEPTED':
            mid=receipt.get("message_id") if isinstance(receipt,dict) and (receipt.get("chat") or {}).get("id")==recipient else None
            await self.runtime.work(recipient,delivery_result,'API_ACCEPTED',None,facts.get('private_chat_id'),mid,self.runtime.bot_id)
        elif error_category in ('private_chat_unavailable','platform_restricted'):
            await self.runtime.work(recipient,delivery_result,error_category.upper(),error_category)
        elif blocked:await self.runtime.work(recipient,delivery_result,'BOT_BLOCKED','bot_blocked')

    async def close(self):
        if self.task:await self.task
        if self.deployment_task:
            self.deployment_task.cancel()
            await asyncio.gather(self.deployment_task,return_exceptions=True)
