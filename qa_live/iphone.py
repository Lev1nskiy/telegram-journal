"""Ограниченная клиентская проверка. Только отдельный пустой QA-бот и два тестовых профиля."""
from pathlib import Path
import asyncio, json, os, re, secrets, sys, tempfile, time, hashlib, zipfile, getpass, warnings
import httpx
from cryptography.fernet import Fernet
import qrcode

SHA='60dd3033153e805517ef7a683a35b2e5337f8613'
ARCH='78b6dc23b9d9bdddfa86f4187522a76a69baadede26df5c2c7d2e931cccbe0fe'
CAT='2e29203d3fa3d419af6833a295c9127505b8649c8b63fbdc7e074858fcda3a72'
HERE=Path(__file__).resolve().parent
def require(ok):
    if not ok:raise ValueError('Остановка проверки')
def load_candidate(work):
    archive=HERE/'source.zip'
    require(hashlib.sha256(archive.read_bytes()).hexdigest()==ARCH)
    file=HERE/'registry.json'
    require(hashlib.sha256(file.read_bytes()).hexdigest()==CAT)
    with zipfile.ZipFile(archive) as z:
        require(z.comment==SHA.encode())
        z.extractall(work/'code')
    sys.path.insert(0,str(work/'code'))
    if os.name=='nt':
        from qa.local_qa_2511 import windows_import_compat
        windows_import_compat()
    import bot_22_experimental as bot, journal_icons as icons
    require(bot.VERSION=='2.5.3 RC')
    catalog=json.loads(file.read_bytes())
    return bot,icons,catalog
def dedicated(username):
    return bool(re.fullmatch(r'tjqa_[a-z0-9_]{2,24}bot',username,re.I))
def match_callback(cb,uid,message,data):
    msg=cb.get('message',{})
    return (cb.get('from',{}).get('id')==uid and msg.get('chat',{}).get('id')==uid
            and msg.get('message_id')==message and cb.get('data')==data)
def peer_event(msg,uid,cid,phrase):
    return (msg.get('business_connection_id')==cid and msg.get('chat',{}).get('type')=='private'
            and msg['chat'].get('id')==uid and msg.get('from',{}).get('id')==uid
            and msg.get('text')==phrase and not any(k in msg for k in ('forward_origin','sender_business_bot','via_bot','reply_to_message','external_reply')))
def stored(a,b,phrase):
    first=a.store.archive.version(1)
    return bool(first and first.get('message_text')==phrase and b.store.archive.version(1) is None
                and a.store.get('owner')!=b.store.get('owner') and a.store.db is not b.store.db)
def receipt(sent,ids,data):
    entities=sent.get('entities',[])
    rows=sent.get('reply_markup',{}).get('inline_keyboard',[])
    return (any(x.get('type')=='custom_emoji' and x.get('custom_emoji_id')==ids['SEARCH'] for x in entities),
            len(rows)==1 and len(rows[0])==1 and rows[0][0].get('icon_custom_emoji_id')==ids['CHECK']
            and rows[0][0].get('callback_data')==data)
def link(username,key):
    url='https://t.me/'+username+'?start='+key
    print(url)
    qr=qrcode.QRCode(border=2);qr.add_data(url);qr.make(fit=True)
    qr.print_ascii(invert=True)
class ApiFailure(Exception):
    def __init__(self,status,reason):
        self.code=status
        self.category='custom_emoji_rejected' if status==400 and any(x in reason.lower() for x in
            ('custom_emoji_invalid','premium_account_required','custom emoji is not allowed','invalid custom emoji identifier','button_icon_invalid')) else 'other'
class Probe:
    def __init__(self,bot,icons,catalog,work,api):
        self.bot,self.icons,self.catalog,self.work,self.api=bot,icons,catalog,work,api
        self.keys=[secrets.token_urlsafe(18) for _ in range(2)]
        self.tag=secrets.token_hex(6)
        self.phrase='Проверь макет завтра. Код '+self.tag
        self.people={};self.db={};self.conn=None;self.msgs={};self.done=set()
        from journal_accounts import Accounts
        main=bot.open_profile(work/'control.sqlite3',Fernet.generate_key())
        def create(uid,known):
            require(not known and uid in self.people.values())
            role=next(i for i,person in self.people.items() if person==uid)
            db=self.bot.open_profile(self.work/f'{role}.sqlite3',Fernet.generate_key())
            with db.store.db:db.store.put(uid,'owner')
            self.db[role]=db
            return db
        self.router=Accounts(main.store,main,create,bot.handle,bot.ApiError,bot.UPDATES[2:])
        self.icons_api=icons.IconDispatch(icons.EmojiRegistry.from_catalog(catalog))
        self.checks=dict.fromkeys(('catalog_ids','custom_message','custom_buttons','unicode_fallback','ios_light_dark','business_updates','account_isolation'),'NOT_VERIFIED')
        self.notes={}
    def route(self,update):
        require(type(update.get('update_id')) is int)
        self.router.process(update,None,time.time())
    async def card(self,theme):
        # Метки кнопок обозначают явное визуальное подтверждение владельцем iPhone.
        code='ds:'+self.tag+':'+str(len(self.msgs)+1)+':done'
        title={'light':'светлая','dark':'тёмная','standard':'Unicode'}[theme]
        params=dict(chat_id=self.people[0],text=self.icons.heading('search','Deep Search')+
          '\nПроверка на iPhone · '+title+'\n'+('Обычные символы видны?' if theme=='standard' else 'Включите тему «'+title+'». Подтвердите, только если видны обе кастомные иконки без квадратов.'),
          parse_mode='HTML',reply_markup={'inline_keyboard':[[dict(text='✓ Вижу · '+title,callback_data=code)]]})
        async def ok():return True
        if theme=='standard':
            sent=await self.api('sendMessage',**params)
        else:
            sent=await self.icons_api.send(self.api,ApiFailure,'sendMessage',params,None,ok,'search')
            msg,btn=receipt(sent,self.catalog['assignments'],code)
            self.notes[theme+'_entities']=msg
            self.notes[theme+'_icon_button']=btn
            if self.icons_api.disabled_until:
                self.notes['rejection']=True
                require(sent.get('text','').startswith(self.icons.glyph('search')))
                print('Telegram отказал в кастомном оформлении. Проверяем ответ с Unicode.')
                sent=await self.api('sendMessage',chat_id=self.people[0],
                    text='В предыдущем сообщении видны обычные значки лупы и галочки после отказа Telegram?',
                    reply_markup={'inline_keyboard':[[dict(text='Да, вижу Unicode',callback_data=code)]]})
            elif not (msg and btn):
                print('В ответе Telegram нет подтверждения обоих значков.')
        self.msgs[theme]=(sent['message_id'],code)
    async def pair(self,u,role):
        m=u['message']
        uid=m['chat']['id']
        require(uid==m['from']['id'] and uid not in self.people.values() and role not in self.people)
        self.people[role]=uid
        self.route(u)
        store=self.db[role].store
        jobs=[store.unpack(row[0]) for row in store.db.execute('SELECT job FROM queue')]
        with store.db:store.db.execute('DELETE FROM queue')
        require(jobs and self.db[role].store.get('owner')==uid)
        first=jobs[0][1]['text']
        require(all(s in first for s in ('/connect','/tasks','/dialogs','/privacy','Groq')))
        await self.api('sendMessage',chat_id=uid,text=first)
        if role==0:
            await self.card('light')
            print('Откройте вторым тестовым аккаунтом ссылку B. Не привязывайте B к Business.')
            link(self.username,self.keys[1])
        else:
            await self.api('sendMessage',chat_id=uid,text='После подключения тестового профиля A отправьте ему эту фразу без пересылки.',
               reply_markup={'inline_keyboard':[[dict(text='Скопировать фразу',copy_text={'text':self.phrase})]]})
            print('В тестовом профиле A разрешите QA-боту только диалог с B. Сообщения остальных пользователей не принимаются.')
    async def update(self,u):
        if 'message' in u:
            m=u['message']
            if m.get('chat',{}).get('type')!='private' or m.get('from',{}).get('is_bot'):return
            for role,key in enumerate(self.keys):
                if m.get('text')=='/start '+key and (role==0 or 0 in self.people) and role not in self.people:
                    await self.pair(u,role)
            return
        if 0 not in self.people:return
        uid=self.people[0]
        if 'callback_query' in u:
            cb=u['callback_query']
            for theme,(mid,code) in list(self.msgs.items()):
                if theme in self.done or not match_callback(cb,uid,mid,code):continue
                await self.api('answerCallbackQuery',callback_query_id=cb['id'])
                self.done.add(theme)
                if self.notes.get('rejection'):
                    self.checks['unicode_fallback']='PASS'
                    self.notes['fallback_observed_on_phone']=True
                    return
                if theme=='light':await self.card('dark')
                if theme=='dark':
                    if all(self.notes.get(x+'_entities') for x in ('light','dark')):self.checks['custom_message']='PASS'
                    if all(self.notes.get(x+'_icon_button') for x in ('light','dark')):self.checks['custom_buttons']='PASS'
                    if self.checks['custom_message']==self.checks['custom_buttons']=='PASS':self.checks['ios_light_dark']='PASS'
                    await self.card('standard')
                if theme=='standard':self.notes['standard_unicode_observed']=True
            return
        con=u.get('business_connection',{})
        if con and con.get('user',{}).get('id')==uid and con.get('user_chat_id')==uid:
            self.conn=con['id'] if con.get('is_enabled') else None
            self.route(u)
            if self.conn:print('Профиль A подключён. Можно отправить фразу из B.')
            return
        m=u.get('business_message',{})
        if not self.conn or 1 not in self.people or self.checks['business_updates']=='PASS':return
        if not peer_event(m,self.people[1],self.conn,self.phrase):return
        self.route(u)
        if stored(self.db[0],self.db[1],self.phrase):
            self.checks['business_updates']='PASS'
            self.notes['isolated_single_event']=True
            b=self.db[1].store
            require(not b.get('account_update',u['update_id']) and self.db[0].store.get('account_update',u['update_id']))
            require(not b.get('conn',self.conn) and not b.memory.rows(self.people[1]))
            self.notes['router_isolated']=True
            print('Подтверждена изоляция события A от B. Встречное направление проверяется отдельно.')
    async def run(self,username):
        self.username=username
        me=await self.api('getMe')
        require(me.get('username','').lower()==username.lower() and dedicated(username) and me.get('can_connect_to_business'))
        hook=await self.api('getWebhookInfo')
        require(not hook.get('url') and hook.get('pending_update_count')==0)
        ids=self.catalog['verified_ids']
        got=await self.api('getCustomEmojiStickers',custom_emoji_ids=ids)
        require(set(ids)=={x['custom_emoji_id'] for x in got if x.get('set_name','').lower()=='tgiosicons' and x.get('type')=='custom_emoji'})
        self.checks['catalog_ids']='PASS'
        print('Ссылка A для iPhone. Не публикуйте QR и ссылки.')
        link(username,self.keys[0])
        offset=None;until=time.monotonic()+900
        while time.monotonic()<until:
            args=dict(timeout=12,limit=15,allowed_updates=['message','callback_query','business_connection','business_message'])
            if offset is not None:args['offset']=offset
            rows=await self.api('getUpdates',**args)
            for u in rows:
                await self.update(u)
                offset=u['update_id']+1
            if self.notes.get('isolated_single_event') and ('standard' in self.done or self.notes.get('fallback_observed_on_phone')):break
    def close(self):
        self.router.close()
        return dict(scope='CLIENT_PROBE_PARTIAL',source_commit=SHA,archive_sha256=ARCH,checks=self.checks,observations=self.notes,
                    result='NOT_VERIFIED',note='Клиентская проба не выдаёт допуск. Требуется независимая сверка двух профилей, тем и реального отказа.')
async def main():
    os.umask(0o077)
    for k in tuple(os.environ):
        if k.startswith(('VOICE_','JOURNAL_','GROQ_','BOT_TOKEN')):del os.environ[k]
    with tempfile.TemporaryDirectory() as tmp:
        work=Path(tmp)
        bot,icons,catalog=load_candidate(work)
        username=input('Имя отдельного пустого тестового бота tjqa_…bot без @ — ').strip()
        require(dedicated(username))
        require(sys.stdin.isatty())
        warnings.simplefilter('error',getpass.GetPassWarning)
        token=getpass.getpass('Токен тестового бота, ввод скрыт — ').strip()
        require(re.fullmatch('[0-9]{6,16}:[a-zA-Z0-9_-]{30,100}',token))
        async with httpx.AsyncClient(trust_env=False,follow_redirects=False,timeout=22) as client:
            async def api(method,**kw):
                data=(await client.post('https://api.telegram.org/bot'+token+'/'+method,json=kw)).json()
                if not data.get('ok'):raise ApiFailure(data.get('error_code'),data.get('description',''))
                return data['result']
            probe=Probe(bot,icons,catalog,work,api)
            try:await probe.run(username)
            finally:
                report=probe.close()
                path=HERE/('iphone-'+secrets.token_hex(4)+'.json')
                path.write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf8')
                print(path.name,'· проверьте результаты и отключите QA-бота в тестовом профиле A.')
if __name__=='__main__':
    try:asyncio.run(main())
    except (Exception,KeyboardInterrupt) as e:
        print('Проверка остановлена.',type(e).__name__,'Секреты и ответы API не выводятся.')
        sys.exit(1)
