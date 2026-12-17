"""Ingress V3: фиксированные причины, ограниченные метаданные, reconciliation без payload quarantine."""
import time
import asyncio
import tempfile
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor


def classify(method,code,category='api'):
    if code==401:return 'AUTHENTICATION_FAILED','fatal'
    if method=='getUpdates' and code==409:return 'POLLING_CONFLICT','fatal'
    if method=='answerCallbackQuery' and code==400:return 'CALLBACK_EXPIRED','ack'
    if code==429:return 'RATE_LIMITED','retry'
    if method=='getBusinessConnection' and code in (400,403,404):return 'CONNECTION_UNAVAILABLE','reject_route'
    if method.startswith(('send','edit')):
        if code>=500 or category in ('timeout','network','invalid_response'):return 'DELIVERY_UNKNOWN','unknown'
        return 'REQUEST_INVALID','blocked'
    if code>=500 or category in ('timeout','network','invalid_response','capacity_timeout'):return 'EXTERNAL_API_UNAVAILABLE','retry'
    return 'REQUEST_INVALID','blocked'


class Recovery:
    def __init__(self,r):
        self.r=r;self.db=r.db;self.started=time.time();self.last_progress=0.;self.canary_at=0.;self.canary_owner=None
        self.pipeline_at=0.;self.probe_pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix="journal-canary");self.probe_future=None
        self.initial=self.db.execute('SELECT count(*) FROM jr_inbox').fetchone()[0]
        self.db.executescript('''CREATE TABLE IF NOT EXISTS jr_ingress_outcomes(
          id INTEGER PRIMARY KEY,outcome TEXT,reason TEXT,method TEXT,code INTEGER,expires REAL,at REAL,lane BLOB,historical INTEGER);
          CREATE INDEX IF NOT EXISTS jr_outcomes_expiry ON jr_ingress_outcomes(expires);
          CREATE TABLE IF NOT EXISTS jr_reconciled(id INTEGER PRIMARY KEY,expires REAL);
          CREATE INDEX IF NOT EXISTS jr_reconciled_expiry ON jr_reconciled(expires);
          CREATE TABLE IF NOT EXISTS jr_recovery_v4(id INTEGER PRIMARY KEY,decision TEXT,expires REAL);
          CREATE TABLE IF NOT EXISTS jr_ingress_trace(id INTEGER PRIMARY KEY,event_type TEXT,stage TEXT,method TEXT,
          code INTEGER,category TEXT,attempts INTEGER,state TEXT,decision TEXT,reason TEXT,received REAL,expires REAL,at REAL);''')
        self.repair()

    def repair(self):
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO jr_ingress SELECT id,'PENDING',0,NULL,expires FROM jr_inbox")
            self.db.execute('UPDATE jr_ingress SET expires=(SELECT expires FROM jr_inbox q WHERE q.id=jr_ingress.id) WHERE id IN (SELECT id FROM jr_inbox)')
            self.db.execute("UPDATE jr_ingress SET state='RESOLVED',reason='ORPHAN_METADATA' WHERE state!='RESOLVED' AND NOT EXISTS(SELECT 1 FROM jr_inbox q WHERE q.id=jr_ingress.id)")
            self.db.execute('DELETE FROM jr_ingress_outcomes WHERE expires<=?',(time.time(),))
            self.db.execute('DELETE FROM jr_reconciled WHERE expires<=?',(time.time(),))

    def resolve(self,row,outcome,reason,method=None,code=None):
        current=self.db.execute('SELECT lane FROM jr_inbox WHERE id=?',(row[0],)).fetchone()
        if not current:return
        now=time.time();historic=row[2]<=self.started
        with self.db:
            self.db.execute('INSERT OR REPLACE INTO jr_ingress_outcomes VALUES (?,?,?,?,?,?,?,?,?)',(row[0],outcome,reason,method,code,row[3],now,current[0],historic))
            self.db.execute("UPDATE jr_ingress SET state='RESOLVED',reason=? WHERE id=?",(reason,row[0]))
            self.db.execute('DELETE FROM jr_inbox WHERE id=?',(row[0],))
            self.db.execute('DELETE FROM jr_recovery_v4 WHERE id=?',(row[0],))
        if outcome not in ('EXPIRED','ORPHAN'):
            self.last_progress=now;self.r.last_ingress_progress=now
        notify=getattr(self.r,'_notify_ingress_waiters',None)
        if notify is not None:notify()

    def account_only(self,ident):
        value=self.db.execute('SELECT decision FROM jr_recovery_v4 WHERE id=?',(ident,)).fetchone()
        return bool(value and value[0]=='ACCOUNT_ONLY')

    def readiness(self):
        if self.db.execute("SELECT 1 FROM jr_inbox q JOIN jr_ingress x USING(id) WHERE x.state IN ('TERMINAL','UNKNOWN') LIMIT 1").fetchone():return 'AVAILABLE_DEGRADED'
        return 'RECOVERING' if self.db.execute('SELECT 1 FROM jr_inbox LIMIT 1').fetchone() else 'READY'

    def trace(self,row,update,decision,reason,method='unknown',code=None,category='legacy'):
        kinds=('message','callback_query','business_message','edited_business_message','deleted_business_messages','business_connection')
        kind=next((k for k in kinds if k in update),'unknown')
        with self.db:
            self.db.execute('INSERT OR REPLACE INTO jr_ingress_trace VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',
              (row[0],kind,'reconcile',method,code,category,row[6],row[7],decision,reason,row[2],row[3],time.time()))
            self.db.execute('DELETE FROM jr_ingress_trace WHERE id IN (SELECT id FROM jr_ingress_trace ORDER BY at DESC LIMIT -1 OFFSET 4096)')

    async def reconcile(self):
        with self.db:
            for table in ('jr_ingress_outcomes','jr_reconciled','jr_recovery_v4','jr_ingress_trace'):
                self.db.execute('DELETE FROM '+table+' WHERE expires<=?',(time.time(),))
        if self.db.execute('SELECT 1 FROM jr_inbox q LEFT JOIN jr_ingress x ON x.id=q.id WHERE x.id IS NULL LIMIT 1').fetchone():self.repair()
        rows=self.db.execute("SELECT q.id,q.data,q.received,q.expires,q.owner,q.due,q.attempts,x.state,x.reason FROM jr_inbox q JOIN jr_ingress x ON q.id=x.id WHERE x.state IN ('TERMINAL','UNKNOWN','PROCESSING') AND NOT EXISTS(SELECT 1 FROM jr_recovery_v4 z WHERE z.id=q.id) ORDER BY q.id LIMIT 16").fetchall()
        from journal_accounts import Accounts
        from journal_commands import COMMANDS
        safe_commands={'/'+c.name for c in COMMANDS if c.handler in ('owner','archive','ui','search','memory','voice','probe')} | {'/runtime_status','/version'}
        for row in rows:
            if row[0] in self.r.handling or any(v['owner']==row[4] and not v['export'] for v in self.r.pending_work.values()):continue
            try:update=self.r.central.unpack(row[1])
            except Exception:
                self.trace(row,{},'FENCED','PAYLOAD_UNREADABLE')
                with self.db:self.db.execute('INSERT OR REPLACE INTO jr_recovery_v4 VALUES (?,?,?)',(row[0],'FENCED',row[3]))
                continue
            decision='FENCED';reason='UNPROVEN_LEGACY_EFFECT'
            owner=Accounts.private_sender(update.get('message') or {}) or Accounts.callback_sender(update.get('callback_query') or {},self.r.bot_id) or row[4]
            if self.r.central.get('broadcast_update',row[0]):
                self.trace(row,update,'COMMIT_CONFIRMED','ADMIN_COMMIT_CONFIRMED');self.resolve(row,'APPLIED','ADMIN_COMMIT_CONFIRMED');continue
            if owner and owner in self.r.existing_owners:
                marker=await self.r.work(owner,lambda a:a.store.get('account_update',row[0]))
                if marker:
                    self.trace(row,update,'COMMIT_CONFIRMED','ACCOUNT_COMMIT_CONFIRMED');self.resolve(row,'APPLIED','ACCOUNT_COMMIT_CONFIRMED');continue
            effect=self.db.execute('SELECT campaign FROM jr_admin_effects WHERE id=?',(row[0],)).fetchone()
            text=(update.get('message') or {}).get('text','').strip().split()
            callback=(update.get('callback_query') or {}).get('data','')
            business=any(k in update for k in ('business_message','edited_business_message','deleted_business_messages','business_connection'))
            # Проверенный account handler: SQLite-транзакция + durable outbox + account_update.
            # Неизвестная административная отправка остаётся fenced даже при EXTERNAL_API_UNAVAILABLE.
            if not effect and (business or owner and text and text[0] in safe_commands and not text[0].startswith('/broadcast') or owner and callback and not callback.startswith(('jbm:','jbc:'))):
                if row[8] in ('EXTERNAL_API_UNAVAILABLE','RESTART_RECOVERY','SHUTDOWN_CANCELLED','OWNER_BUSY',None,'RECONCILIATION_REQUIRED') or row[7] in ('UNKNOWN','PROCESSING'):
                    decision='ACCOUNT_ONLY';reason='TRANSACTIONAL_ACCOUNT_REPLAY'
            if callback.startswith(('jbm:','jbc:')):
                # Read-only старую карточку безопасно отклонить, не повторяя внешний ответ.
                import re
                read=re.fullmatch(r'jbm:(\d+):(home|active|scheduled|history|stats|audience|refresh|settings):(\d+)',callback)
                status=re.fullmatch(r'jbc:(\d+):([0-9a-f]{12}):(\d+):status',callback)
                if owner and ((read and int(read[1])==owner) or (status and int(status[1])==owner)):
                    self.trace(row,update,'SUPERSEDED','LEGACY_READ_QUERY_SUPERSEDED');self.resolve(row,'REJECTED','LEGACY_READ_QUERY_SUPERSEDED');continue
            self.trace(row,update,decision,reason)
            with self.db:
                self.db.execute('INSERT OR REPLACE INTO jr_recovery_v4 VALUES (?,?,?)',(row[0],decision,row[3]))
                if decision=='ACCOUNT_ONLY':
                    self.db.execute("UPDATE jr_ingress SET state='RETRY',reason=? WHERE id=?",(reason,row[0]))
                    self.db.execute('UPDATE jr_inbox SET due=0 WHERE id=?',(row[0],))
                elif row[7]=='PROCESSING':self.db.execute("UPDATE jr_ingress SET state='UNKNOWN',reason='RECONCILIATION_REQUIRED' WHERE id=?",(row[0],))

    def pipeline_probe(self):
        from cryptography.fernet import Fernet
        # Отдельная временная БД, никаких ключей/профилей/сообщений владельца.
        with tempfile.TemporaryDirectory(prefix='journal-canary-') as folder:
            account=self.r.bot.open_profile(Path(folder)/'probe.sqlite3',Fernet.generate_key())
            try:
                with account.store.db:account.store.put(-1,'owner')
                account.store.db.execute('CREATE TABLE jr_priority(id INTEGER PRIMARY KEY,priority INTEGER,created REAL)')
                update={'update_id':-1,'message':{'chat':{'id':-1,'type':'private'},'from':{'id':-1},'text':'/version'}}
                self.r.apply(account,update,time.time(),None);self.r.apply(account,update,time.time(),None)
                jobs=account.store.db.execute('SELECT job FROM queue').fetchall()
                return len(jobs)==1 and self.r.bot.VERSION in account.store.unpack(jobs[0][0])[1]['text'] and bool(account.store.get('account_update',-1))
            finally:account.close()

    async def canary(self):
        if self.probe_future is None or self.probe_future.done():
            if time.time()-self.pipeline_at>=3:self.probe_future=self.probe_pool.submit(self.pipeline_probe)
        if self.probe_future is not None:
            try:
                async with asyncio.timeout(2):
                    if await asyncio.shield(asyncio.wrap_future(self.probe_future)):self.pipeline_at=time.time()
                self.probe_future=None
            except Exception:self.r.metrics.count('pipeline_probe_failed')
        blocked={v[0] for v in self.db.execute("SELECT DISTINCT q.owner FROM jr_inbox q JOIN jr_ingress x ON x.id=q.id WHERE x.state IN ('TERMINAL','UNKNOWN')")}
        for (owner,) in self.db.execute('SELECT user_id FROM journal_accounts').fetchall():
            if owner in blocked:continue
            good=await self.r.work(owner,lambda a:a.store.db.execute('SELECT 1').fetchone()==(1,) and a.store.get('owner')==owner)
            if good:self.canary_at=time.time();self.canary_owner=owner;return

    def snapshot(self):
        blocked=self.db.execute("SELECT count(DISTINCT q.lane) FROM jr_inbox q JOIN jr_ingress x ON x.id=q.id WHERE x.state IN ('TERMINAL','UNKNOWN')").fetchone()[0]
        completed=self.db.execute("SELECT count(*) FROM jr_ingress_outcomes WHERE historical=1 AND at>=? AND outcome IN ('APPLIED','REJECTED','REVOKED')",(self.started,)).fetchone()[0]
        remaining=self.db.execute('SELECT count(*) FROM jr_inbox WHERE received<=?',(self.started,)).fetchone()[0]
        independent=self.db.execute("SELECT 1 FROM jr_ingress_outcomes o WHERE o.at>=? AND o.outcome IN ('APPLIED','REJECTED') AND NOT EXISTS(SELECT 1 FROM jr_inbox q JOIN jr_ingress x ON x.id=q.id WHERE q.lane=o.lane AND x.state IN ('TERMINAL','UNKNOWN')) LIMIT 1",(self.started,)).fetchone()
        lanes=self.db.execute("SELECT q.lane,count(*),MIN(q.received),MAX(x.state IN ('TERMINAL','UNKNOWN')) FROM jr_inbox q JOIN jr_ingress x USING(id) GROUP BY q.lane").fetchall()
        runnable=sum(not v[3] for v in lanes)
        return dict(runnable_lanes=runnable,lane_summary=[{'count':v[1],'oldest_age':max(0,time.time()-v[2]),'blocked':bool(v[3])} for v in lanes[:64]],initial=self.initial,completed=completed,remaining=remaining,last_progress=self.last_progress,
          canary_at=self.canary_at,blocked_lanes=blocked,isolated=bool(blocked and independent and time.time()-self.canary_at<10 and time.time()-self.pipeline_at<10 and (not runnable or time.time()-self.last_progress<15)),
          outcomes=dict(self.db.execute('SELECT outcome,count(*) FROM jr_ingress_outcomes GROUP BY outcome')),
          progressing=bool(completed and time.time()-self.last_progress<15))
