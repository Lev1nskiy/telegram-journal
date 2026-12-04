"""Отдельная ограниченная очередь только для аутентифицированных read-only команд.

SENDING после рестарта становится UNKNOWN: неопределённую доставку не повторяем.
Payload зашифрован исходным ключом; срок жизни не продлевается.
"""
import asyncio
import time
from journal_accounts import Accounts


def command(update):
    message = update.get('message') or {}
    if not Accounts.private_sender(message):
        return None
    text = message.get('text', '').strip()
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
            return ('Журнал ' + self.r.bot.VERSION + '. Уведомления о правках и удалениях. '
                    'Обычные входящие сохраняются тихо в доступных диалогах Telegram. '
                    'Новые архивы — 30 дней; прежние сроки и явные запреты сохранены. '
                    'Memory и распознавание голосовых включены постоянно. /help')
        if name == '/help':
            from journal_commands import help_text
            return help_text()
        return ('Journal ' + self.r.bot.VERSION + '. Управление доступно. '
                'Состояние очереди: ' + self.r.recovery.readiness() + '.')

    def enqueue(self, row, update):
        owner = Accounts.private_sender(update['message'])
        if not owner or not command(update):
            raise ValueError('CONTROL_AUTH_FAILED')
        action=command(update)
        payload = self.r.central.pack({'chat_id': owner, 'text': self.render(action),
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
        rows=self.r.db.execute("SELECT id,data,expires,owner FROM jr_control WHERE state='PENDING' AND due<=? AND owner NOT IN (SELECT owner FROM jr_control WHERE state='SENDING') ORDER BY id LIMIT 1", (time.time(),)).fetchall()
        if rows:
            row=rows[0]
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
                await self.r.icons.send(call,self.r.bot.ApiError,'sendMessage',params,None,valid,semantic=semantic)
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
