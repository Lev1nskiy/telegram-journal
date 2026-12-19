"""Отдельная ограниченная очередь только для аутентифицированных read-only команд.

SENDING после рестарта становится UNKNOWN: неопределённую доставку не повторяем.
Payload зашифрован исходным ключом; срок жизни не продлевается.
"""
import asyncio
import time
from journal_accounts import Accounts


def command(update):
    if not isinstance(update, dict):
        return None
    message = update.get('message')
    if not isinstance(message, dict) or not Accounts.private_sender(message):
        return None
    text = message.get('text')
    if not isinstance(text, str):
        return None
    text = text.strip()
    return text if text in ('/version', '/runtime_status', '/help') else None


class ControlPlane:
    def __init__(self, runtime):
        self.r = runtime
        self.active = {}
        self.probe_at = 0.
        self.next_send = 0.
        self.r.db.executescript('''CREATE TABLE IF NOT EXISTS jr_control(
          id INTEGER PRIMARY KEY,data BLOB NOT NULL,expires REAL NOT NULL,
          state TEXT NOT NULL,due REAL NOT NULL DEFAULT 0,owner INTEGER NOT NULL);
          CREATE INDEX IF NOT EXISTS jr_control_expiry ON jr_control(expires);''')
        with self.r.db:
            self.r.db.execute("UPDATE jr_control SET state='UNKNOWN' WHERE state='SENDING'")

    def render(self, name):
        if name == '/version':
            voice = self.r.voice.short_status_text() if getattr(self.r, 'voice', None) else ''
            return ('Журнал ' + self.r.bot.VERSION + '. Уведомления о правках и удалениях. '
                    'Обычные входящие сохраняются тихо в доступных диалогах Telegram. '
                    'Новые архивы — 30 дней; прежние сроки и явные запреты сохранены. '
                    'Memory работает постоянно. ' + (voice + ' ' if voice else '') + '/help')
        if name == '/help':
            from journal_commands import help_text
            return help_text()
        voice = self.r.voice if getattr(self.r, 'voice', None) else None
        if voice is not None:
            snap = voice.snapshot()
            lines = [
                'Journal ' + self.r.bot.VERSION + '. Управление доступно.',
                'Состояние очереди: ' + self.r.recovery.readiness() + '.',
                snap.get('explanation', 'Голосовой контур: состояние недоступно.'),
                'Очередь голосовых: ' + str(snap.get('queue_size', 0)) + '.',
            ]
            if snap.get('action'):
                lines.append('Действие: ' + str(snap['action']))
            return '\n'.join(lines)
        return ('Journal ' + self.r.bot.VERSION + '. Управление доступно. '
                'Состояние очереди: ' + self.r.recovery.readiness() + '.')

    def notify_operator(self, text, icon='info'):
        """Queue one deduplicated operator message in the bounded control plane."""
        owner = getattr(self.r, 'primary_owner', None)
        if not owner or not isinstance(text, str) or not text.strip() or len(text) > 3500:
            return False
        try:
            payload = self.r.central.pack({
                'chat_id': owner, 'text': text, '_journal_icon': icon,
            })
            with self.r.db:
                row = self.r.db.execute('SELECT min(id) FROM jr_control').fetchone()
                current = row[0] if row and isinstance(row[0], int) else 0
                new_id = min(-1, current - 1) if current < 0 else -1
                count, size = self.r.db.execute(
                    "SELECT count(*),COALESCE(sum(length(data)),0) FROM jr_control "
                    "WHERE state IN ('PENDING','SENDING')"
                ).fetchone()
                if count >= 64 or size + len(payload) > 512 * 1024:
                    return False
                self.r.db.execute(
                    "INSERT INTO jr_control VALUES (?,?,?,'PENDING',0,?)",
                    (new_id, payload, time.time() + 86400, owner),
                )
            return True
        except Exception:
            return False

    def enqueue(self, row, update):
        if not isinstance(update, dict) or not isinstance(update.get('message'), dict):
            self.r.recovery.resolve(row, 'REJECTED', 'CONTROL_AUTH_FAILED')
            self.r.metrics.count('control_rejected')
            return
        owner = Accounts.private_sender(update.get('message'))
        action = command(update)
        if not owner or not action:
            # A malformed or redacted row must never terminate the scheduler.
            self.r.recovery.resolve(row, 'REJECTED', 'CONTROL_AUTH_FAILED')
            self.r.metrics.count('control_rejected')
            return
        if owner in self.r.broadcast.admins:
            from broadcast_admin import _clear_pending_input
            _clear_pending_input(self.r.broadcast,owner,cancel_empty_draft=True)
        from journal_screen import clean_id
        cleanup=clean_id(update['message'],owner)
        seen_id=update['message'].get('message_id')
        meta={'_screen_command':(action[1:],cleanup,seen_id)} if cleanup else {}
        payload = self.r.central.pack({'chat_id': owner, 'text': self.render(action),**meta,
                                      '_journal_icon':'journal' if action=='/version' else 'info'})
        count,size=self.r.db.execute("SELECT count(*),COALESCE(sum(length(data)),0) FROM jr_control WHERE state IN ('PENDING','SENDING','UNKNOWN')").fetchone()
        if count>=256 or size+len(payload)>2*1024*1024:
            with self.r.db:self.r.db.execute('UPDATE jr_inbox SET due=? WHERE id=?',(time.time()+1,row[0]))
            self.r.metrics.count('control_backpressure')
            return
        with self.r.db:
            self.r.db.execute("INSERT OR IGNORE INTO jr_control VALUES (?,?,?,'PENDING',0,?)",
                              (row[0], payload, row[3], owner))
            self.r.recovery.resolve(row, 'APPLIED', 'CONTROL_DURABLE_COMMIT')
            self.r.db.execute("DELETE FROM jr_control WHERE id IN (SELECT id FROM jr_control WHERE state IN ('SENT','REJECTED') ORDER BY id DESC LIMIT -1 OFFSET 4096)")

    def tick(self):
        # Probe проверяет render/шифрование/чтение того же формата, без отправок.
        try:
            if time.time()-self.probe_at<1:
                return self.schedule_delivery()
            value = {'chat_id': 0, 'text': self.render('/version')}
            if self.r.central.unpack(self.r.central.pack(value)) == value:
                self.probe_at = time.time()
        except Exception:
            self.r.metrics.count('control_probe_failed')
        with self.r.db:
            expired = self.r.db.execute("SELECT count(*) FROM jr_control WHERE expires<=? AND state='PENDING'", (time.time(),)).fetchone()[0]
            self.r.db.execute('DELETE FROM jr_control WHERE expires<=?', (time.time(),))
        if expired:
            self.r.metrics.count('control_expired', expired)
        self.schedule_delivery()

    def schedule_delivery(self):
        self.active = {owner:task for owner,task in self.active.items() if not task.done()}
        if len(self.active)>=2 or time.monotonic()<self.next_send:
            return
        # Занятый получатель не должен блокировать быструю очередь остальных.
        candidates=self.r.db.execute("""SELECT id,data,expires,owner FROM jr_control
            WHERE state='PENDING' AND due<=? AND owner NOT IN
            (SELECT owner FROM jr_control WHERE state='SENDING') ORDER BY id LIMIT 256""",(time.time(),))
        row=next((item for item in candidates if item[3] not in self.r.sending and item[3] not in self.active),None)
        candidates.close()
        if row:
            # Скорость ограничивает общий transport; второй искусственный timer
            # превращал 20/s в ~16/s из-за шага scheduler 20ms.
            self.next_send=time.monotonic()
            self.active[row[3]]=self.r.spawn(self.deliver(row))

    async def deliver(self,row):
        ident, raw, expires, owner = row
        with self.r.db:
            self.r.db.execute("UPDATE jr_control SET state='SENDING' WHERE id=?", (ident,))
        started = time.monotonic()
        try:
            async with asyncio.timeout(min(2.5, max(.001, expires-time.time()))):
                call = getattr(self.r.api, 'control_call', self.r.api.call)
                params=self.r.central.unpack(raw);semantic=params.pop('_journal_icon',None)
                async def valid():
                    return time.time()<expires
                import journal_screen as ui
                action=params.pop('_screen_command',None)
                method='sendMessage'
                if action and self.r.db.execute('SELECT 1 FROM journal_accounts WHERE user_id=?',(owner,)).fetchone():
                    def render_screen(account):
                        store=account.store
                        state=ui.current(store,owner,self.r.bot_id)
                        history=state.get('history',[])[:]
                        previous=state.get('section','start')
                        if previous in ui.NAV and previous!=action[0]:
                            history.append(previous)
                        meta=dict(section=action[0],cleanup=action[1],seen_id=action[2] if len(action)>2 else None,
                                  history=history[-12:])
                        return meta,ui.build(store,owner,self.r.bot_id,method,dict(params,_screen=meta))
                    meta,(method,params)=await self.r.profile_work(owner,render_screen)
                else:
                    meta=None
                try:
                    result=await self.r.icons.send(call,self.r.bot.ApiError,method,params,None,valid,semantic=semantic)
                except self.r.bot.ApiError as error:
                    if method!='editMessageText' or error.code!=400:raise
                    if error.category=='message_not_modified':
                        result=dict(chat={'id':owner},message_id=params['message_id'])
                    elif error.category=='edit_unavailable' and await valid():
                        params.pop('message_id')
                        result=await self.r.icons.send(call,self.r.bot.ApiError,'sendMessage',params,None,valid,semantic=semantic)
                    else:raise
                if meta:
                    def commit(account):
                        with account.store.db:
                            ui.delivered(account.store,owner,self.r.bot_id,meta,params,result)
                    await self.r.profile_work(owner,commit)
        except asyncio.CancelledError:
            with self.r.db:
                self.r.db.execute("UPDATE jr_control SET state='UNKNOWN' WHERE id=?", (ident,))
            raise
        except self.r.bot.ApiError as error:
            self.r.error(error)
            safe = error.code == 429 or error.category == 'capacity_timeout'
            with self.r.db:
                self.r.db.execute('UPDATE jr_control SET state=?,due=? WHERE id=?',
                    ('PENDING' if safe else 'REJECTED' if error.code in (400,403,404) else 'UNKNOWN',
                     time.time()+max(1,error.retry), ident))
        except Exception:
            with self.r.db:
                self.r.db.execute("UPDATE jr_control SET state='UNKNOWN' WHERE id=?", (ident,))
        else:
            with self.r.db:
                self.r.db.execute("UPDATE jr_control SET state='SENT' WHERE id=?", (ident,))
                self.r.db.execute("UPDATE jr_control SET data=X'' WHERE id=?", (ident,))
            self.r.metrics.count('control_delivered')
            self.r.metrics.sample('control_delivery_seconds', time.monotonic()-started)

    def snapshot(self):
        return {'probe_at': self.probe_at, 'probe': 'LOCAL_RENDER_ENCRYPTION',
                'states': dict(self.r.db.execute('SELECT state,count(*) FROM jr_control GROUP BY state'))}
