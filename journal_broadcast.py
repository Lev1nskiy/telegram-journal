"""Durable, admin-only project announcements. No Business-chat sends or paid fallback.

The central DB belongs to the runtime event loop; profile facts are obtained via
its existing workers. Ambiguous network outcomes never retry automatically.
"""
import asyncio
import os
import re
import secrets
import time
from urllib.parse import urlsplit

CATEGORIES = {'updates':'Обновления','service':'Сервисные объявления','news':'Новости'}
TERMINAL = {'CANCELLED','COMPLETED','PARTIAL','FAILED'}
MAX_RECIPIENTS = 10000


def configured_admins(value=None):
    value=os.environ.get('JOURNAL_BROADCAST_ADMINS','') if value is None else value
    return frozenset(int(v) for v in value.split(',') if re.fullmatch(r'[1-9]\d{0,15}',v.strip()) for v in [v.strip()])


def preferences(store):
    saved=store.get('broadcast_preferences',store.get('owner')) or {}
    return {category:saved.get(category,True) is True for category in CATEGORIES}


def profile_facts(account, category):
    store=account.store;owner=store.get('owner')
    connections=[cid for cid in (store.get('jn_connections') or []) if store.get('conn',cid) is True]
    return {'eligible':bool(store.get('broadcast_started',owner) and connections
                           and not store.get('broadcast_blocked',owner) and preferences(store)[category]),
            'connections':connections}


def payload_from(message):
    """Accept the administrator's supplied content; never forward an archive or file URL."""
    from journal_diff import units, entities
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
        if units(text)>1024:raise ValueError('Подпись должна быть не длиннее 1024 символов Telegram.')
        if text:result['caption']=text
        source='caption_entities'
    # Keep only native text formatting, with validated UTF-16 boundaries/URLs.
    accepted=entities(message.get(source) or [],text)
    if accepted:
        allowed={'bold','italic','underline','strikethrough','spoiler','code','pre','text_link','blockquote','expandable_blockquote'}
        clean=[{k:v for k,v in e.items() if k in ('type','offset','length','url','language')}
               for e in message.get(source,[]) if e.get('type') in allowed
               and entities([e],text)]
        if clean:result['entities' if method=='sendMessage' else 'caption_entities']=clean
    return method,result


class BroadcastManager:
    def __init__(self,runtime,admins=None):
        self.runtime=runtime;self.store=runtime.central;self.db=runtime.db
        self.admins=configured_admins() if admins is None else frozenset(admins)
        self.task=None;self.next_send=0.;self.round_robin=''
        self.db.executescript('''
          CREATE TABLE IF NOT EXISTS jb_campaigns(id TEXT PRIMARY KEY,state TEXT NOT NULL,
            due REAL NOT NULL,revision INTEGER NOT NULL,data BLOB NOT NULL,deployment TEXT UNIQUE);
          CREATE TABLE IF NOT EXISTS jb_deliveries(campaign TEXT NOT NULL,recipient INTEGER NOT NULL,
            status TEXT NOT NULL,due REAL NOT NULL DEFAULT 0,attempts INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY(campaign,recipient));
          CREATE INDEX IF NOT EXISTS jb_due ON jb_deliveries(status,due,campaign);
        ''')
        with self.db:
            # Crash between HTTP and commit has unknowable external outcome.
            self.db.execute("UPDATE jb_deliveries SET status='UNKNOWN_DELIVERY' WHERE status='SENDING'")

    def admin(self,owner):
        if type(owner) is not int or owner not in self.admins:raise PermissionError('Доступ только администратору.')

    def get(self,owner,ident):
        self.admin(owner)
        row=self.db.execute('SELECT state,due,revision,data FROM jb_campaigns WHERE id=?',(ident,)).fetchone()
        if not row:raise ValueError('Кампания не найдена.')
        return dict(self.store.unpack(row[3]),id=ident,state=row[0],due=row[1],revision=row[2])

    def save(self,campaign):
        with self.db:
            self.db.execute('UPDATE jb_campaigns SET state=?,due=?,revision=?,data=? WHERE id=?',
                            (campaign['state'],campaign['due'],campaign['revision'],self.store.pack(campaign),campaign['id']))

    def create(self,owner,category='news',*,version=None):
        self.admin(owner)
        if category not in CATEGORIES:raise ValueError('Неизвестная категория.')
        if self.db.execute("SELECT count(*) FROM jb_campaigns WHERE state='DRAFT'").fetchone()[0]>=50:
            raise ValueError('Слишком много черновиков; отмени лишние.')
        ident=secrets.token_hex(6)
        campaign=dict(id=ident,owner=owner,category=category,state='DRAFT',due=0,revision=0,created=time.time(),version=version)
        with self.db:self.db.execute('INSERT INTO jb_campaigns VALUES (?,?,?,?,?,NULL)',(ident,'DRAFT',0,0,self.store.pack(campaign)))
        return campaign

    def content(self,owner,ident,message):
        campaign=self.get(owner,ident)
        if campaign['state']!='DRAFT':raise ValueError('Кампания уже подтверждена.')
        method,payload=payload_from(message)
        campaign.update(method=method,payload=payload,revision=campaign['revision']+1)
        campaign.pop('previewed',None);self.save(campaign);return campaign

    def add_button(self,owner,ident,label,url):
        campaign=self.get(owner,ident);parts=urlsplit(url)
        if campaign['state']!='DRAFT' or not campaign.get('payload'):raise ValueError('Сначала добавь содержимое черновика.')
        if not 1<=len(label)<=48 or parts.scheme not in ('https','http') or not parts.netloc or parts.username or len(url)>2048:
            raise ValueError('Нужны подпись до 48 символов и HTTP(S) URL.')
        keyboard=campaign['payload'].setdefault('reply_markup',{}).setdefault('inline_keyboard',[])
        if len(keyboard)>=5:raise ValueError('До пяти URL-кнопок.')
        keyboard.append([dict(text=label,url=url)])
        campaign['revision']+=1;campaign.pop('previewed',None);self.save(campaign)

    async def eligible(self,owner,category,refresh=False):
        facts=await self.runtime.work(owner,profile_facts,category)
        if not facts['eligible']:return False
        if refresh:
            # A fresh Telegram connection check immediately precedes every delivery.
            if not any([await self.runtime.refresh_access(owner,cid,force=True) for cid in facts['connections']]):return False
            return (await self.runtime.work(owner,profile_facts,category))['eligible']
        return True

    async def recipients(self,category):
        owners=[r[0] for r in self.db.execute('SELECT user_id FROM journal_accounts ORDER BY user_id LIMIT ?',(MAX_RECIPIENTS+1,))]
        if len(owners)>MAX_RECIPIENTS:raise ValueError('Больше 10000 профилей: требуется разбиение аудитории.')
        result=[]
        for owner in owners:
            if await self.eligible(owner,category):result.append(owner)
        return result

    async def preview(self,owner,ident):
        campaign=self.get(owner,ident)
        if campaign['state']!='DRAFT' or not campaign.get('payload'):raise ValueError('Сначала добавь содержимое.')
        recipients=await self.recipients(campaign['category'])
        campaign.update(previewed=campaign['revision'],recipient_count=len(recipients));self.save(campaign)
        await self.enqueue(owner,campaign['method'],campaign['payload'])
        await self.say(owner,f"Предпросмотр · {ident}\nКатегория: {CATEGORIES[campaign['category']]}\nПодходящих получателей сейчас: {len(recipients)}\nОтправка только после подтверждения.",
            [[self.button('Подтвердить',campaign,'confirm'),self.button('Отменить',campaign,'cancel')]])

    async def confirm(self,owner,ident,revision):
        campaign=self.get(owner,ident)
        if (campaign['state']!='DRAFT' or campaign['revision']!=revision
                or campaign.get('previewed')!=revision):raise ValueError('Черновик изменился или уже подтверждён. Повтори предпросмотр.')
        recipients=await self.recipients(campaign['category'])
        campaign=self.get(owner,ident)  # Recheck after await: cancel/edit may have happened.
        if campaign['state']!='DRAFT' or campaign['revision']!=revision:raise ValueError('Черновик изменился.')
        if self.db.execute("SELECT count(*) FROM jb_deliveries WHERE status IN ('PENDING','RETRY','SENDING')").fetchone()[0]+len(recipients)>20000:
            raise ValueError('Очередь рассылок заполнена.')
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

    def stats(self,owner,ident):
        campaign=self.get(owner,ident)
        counts=dict(self.db.execute('SELECT status,count(*) FROM jb_deliveries WHERE campaign=? GROUP BY status',(ident,)))
        return {'id':ident,'state':campaign['state'],'created':campaign['created'],'due':campaign['due'],
                'started':campaign.get('started'),'finished':campaign.get('finished'),'counts':counts,'total':sum(counts.values())}

    def finish_campaign(self,ident):
        counts=dict(self.db.execute('SELECT status,count(*) FROM jb_deliveries WHERE campaign=? GROUP BY status',(ident,)))
        if any(counts.get(s,0) for s in ('PENDING','RETRY','SENDING')):return
        row=self.db.execute('SELECT data,state FROM jb_campaigns WHERE id=?',(ident,)).fetchone()
        if not row or row[1] in TERMINAL:return
        campaign=self.store.unpack(row[0]);campaign['state']='PARTIAL' if counts.get('FAILED') or counts.get('UNKNOWN_DELIVERY') else 'COMPLETED'
        campaign['finished']=time.time();self.save(campaign)

    async def enqueue(self,owner,method,payload):
        def send(account):
            with account.store.db:account.store.send(method,chat_id=owner,**payload)
        await self.runtime.work(owner,send)

    async def say(self,owner,text,keyboard=None):
        payload={'text':text}
        if keyboard is not None:payload['reply_markup']={'inline_keyboard':keyboard}
        await self.enqueue(owner,'sendMessage',payload)

    @staticmethod
    def button(label,campaign,action):
        return {'text':label,'callback_data':f"jb:{campaign['id']}:{campaign['revision']}:{action}"}

    async def handle(self,update):
        from journal_accounts import Accounts
        message=update.get('message') or {};query=update.get('callback_query') or {}
        owner=Accounts.private_sender(message) if message else Accounts.callback_sender(query,self.runtime.bot_id)
        text=message.get('text') or '';data=query.get('data') or ''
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
                if action=='confirm':await self.confirm(owner,ident,int(revision));await self.say(owner,'Рассылка подтверждена. /broadcast_stats '+ident)
                elif action=='cancel':self.cancel(owner,ident,int(revision));await self.say(owner,'Рассылка отменена.')
                else:await self.preview(owner,ident)
                await self.runtime.api.call('answerCallbackQuery',callback_query_id=query['id'])
            elif command in ('/broadcast','/announce_update'):
                category=text.split(maxsplit=1)[1].strip() if ' ' in text else 'news'
                version=None
                if command=='/announce_update':version=category;category='updates'
                campaign=self.create(owner,category,version=version)
                with self.db:self.store.put(campaign['id'],'broadcast_input',owner,expires_at=int(time.time())+1800)
                await self.say(owner,f"Черновик {campaign['id']} · {CATEGORIES[category]}\nОтправь текст, фото, видео или документ. Затем будет предпросмотр и подтверждение.\n/cancel — выйти из ввода.")
            elif pending and not command.startswith('/broadcast'):
                with self.db:self.store.forget('broadcast_input',owner)
                if text=='/cancel':self.cancel(owner,pending);await self.say(owner,'Черновик отменён.')
                elif text.startswith('/'):return False
                else:self.content(owner,pending,message);await self.preview(owner,pending)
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
        if self.task and not self.task.done() or time.monotonic()<self.next_send:return
        self.next_send=time.monotonic()+.2  # <=5 broadcast sends/s, below shared transport limit.
        self.task=asyncio.create_task(self.step())

    async def step(self):
        now=time.time()
        row=self.db.execute("""SELECT j.campaign,j.recipient,j.attempts,c.data,c.state FROM jb_deliveries j
          JOIN jb_campaigns c ON c.id=j.campaign WHERE c.state IN ('RUNNING','SCHEDULED') AND c.due<=?
          AND j.status IN ('PENDING','RETRY') AND j.due<=?
          ORDER BY (j.campaign>?) DESC,j.campaign,j.due,j.recipient LIMIT 1""",(now,now,self.round_robin)).fetchone()
        if not row:return
        ident,recipient,attempts,blob,_=row;campaign=self.store.unpack(blob);self.round_robin=ident
        # Reminder/normal outbox for the recipient takes precedence.
        def busy(account):return bool(account.store.db.execute('SELECT 1 FROM queue LIMIT 1').fetchone())
        if await self.runtime.work(recipient,busy):return
        status='SKIPPED';retry_at=0;blocked=False;claimed=False
        try:
            eligible=await self.eligible(recipient,campaign['category'],refresh=True)
            current=self.db.execute('SELECT state FROM jb_campaigns WHERE id=?',(ident,)).fetchone()[0]
            if current not in ('RUNNING','SCHEDULED'):return
            if eligible:
                with self.db:
                    self.db.execute("UPDATE jb_deliveries SET status='SENDING',attempts=attempts+1 WHERE campaign=? AND recipient=?",(ident,recipient))
                    campaign.update(state='RUNNING',started=campaign.get('started',now));self.save(campaign)
                claimed=True
                await self.runtime.api.call(campaign['method'],chat_id=recipient,**campaign['payload'])
                status='API_ACCEPTED'
        except self.runtime.bot.ApiError as error:
            if error.code==429 and attempts<4:
                status='RETRY';retry_at=now+max(1,error.retry,2**attempts)
            elif error.code==403:status='FAILED';blocked=True
            elif error.code in (400,401,404):status='FAILED'
            elif not claimed and attempts<4:status='RETRY';retry_at=now+2**(attempts+1)
            else:status='UNKNOWN_DELIVERY' if claimed else 'FAILED'
        except Exception:
            # Includes a failed eligibility read. No content/exception text is logged.
            status='UNKNOWN_DELIVERY' if claimed else 'FAILED'
        with self.db:
            self.db.execute('UPDATE jb_deliveries SET status=?,due=? WHERE campaign=? AND recipient=?',(status,retry_at,ident,recipient))
            if status=='RETRY' and not claimed:
                self.db.execute('UPDATE jb_deliveries SET attempts=attempts+1 WHERE campaign=? AND recipient=?',(ident,recipient))
            self.finish_campaign(ident)
        if blocked:
            def block(account):
                with account.store.db:account.store.put(True,'broadcast_blocked',recipient)
            await self.runtime.work(recipient,block)
        self.runtime.metrics.count('broadcast_'+status.lower())

    async def close(self):
        if self.task:await self.task
