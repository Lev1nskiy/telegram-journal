"""Ingress V3: фиксированные причины, ограниченные метаданные, reconciliation без payload quarantine."""
import time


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
        self.initial=self.db.execute('SELECT count(*) FROM jr_inbox').fetchone()[0]
        self.db.executescript('''CREATE TABLE IF NOT EXISTS jr_ingress_outcomes(
          id INTEGER PRIMARY KEY,outcome TEXT,reason TEXT,method TEXT,code INTEGER,expires REAL,at REAL,lane BLOB,historical INTEGER);
          CREATE INDEX IF NOT EXISTS jr_outcomes_expiry ON jr_ingress_outcomes(expires);
          CREATE TABLE IF NOT EXISTS jr_reconciled(id INTEGER PRIMARY KEY,expires REAL);
          CREATE INDEX IF NOT EXISTS jr_reconciled_expiry ON jr_reconciled(expires);''')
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
        if outcome not in ('EXPIRED','ORPHAN'):
            self.last_progress=now;self.r.last_ingress_progress=now

    async def reconcile(self):
        with self.db:
            self.db.execute('DELETE FROM jr_ingress_outcomes WHERE expires<=?',(time.time(),))
            self.db.execute('DELETE FROM jr_reconciled WHERE expires<=?',(time.time(),))
        if self.db.execute('SELECT 1 FROM jr_inbox q LEFT JOIN jr_ingress x ON x.id=q.id WHERE x.id IS NULL LIMIT 1').fetchone():self.repair()
        rows=self.db.execute("SELECT q.id,q.data,q.received,q.expires,q.owner,q.due,q.attempts,x.state,x.reason FROM jr_inbox q JOIN jr_ingress x ON q.id=x.id WHERE x.state IN ('TERMINAL','UNKNOWN','PROCESSING') AND NOT EXISTS(SELECT 1 FROM jr_reconciled z WHERE z.id=q.id) ORDER BY q.id LIMIT 16").fetchall()
        for row in rows:
            if row[0] in self.r.handling:continue
            if any(v['owner']==row[4] and not v['export'] for v in self.r.pending_work.values()):continue
            update=self.r.central.unpack(row[1])
            if row[8]=='OWNER_BUSY':
                with self.db:self.db.execute("UPDATE jr_ingress SET state='RETRY',reason='SAFE_PRE_EFFECT_RETRY' WHERE id=?",(row[0],))
                continue
            if self.r.central.get('broadcast_update',row[0]):self.resolve(row,'APPLIED','ADMIN_COMMIT_CONFIRMED');continue
            if self.db.execute('SELECT 1 FROM jr_admin_effects WHERE id=?',(row[0],)).fetchone():continue
            # Только replay-safe account handlers: GET route, транзакция и account_update.
            safe=any(k in update for k in ('business_message','edited_business_message','deleted_business_messages','business_connection'))
            if safe and (row[8] in ('EXTERNAL_API_UNAVAILABLE','RESTART_RECOVERY','SHUTDOWN_CANCELLED',None) or row[7] in ('UNKNOWN','PROCESSING')):
                with self.db:
                    event=next((update[k] for k in ('business_message','edited_business_message','deleted_business_messages') if k in update),{})
                    cid=event.get('business_connection_id')
                    if cid:self.db.execute('DELETE FROM journal_connections WHERE connection=?',(self.r.central.index(('business_route',cid)),))
                    self.db.execute('INSERT OR IGNORE INTO jr_reconciled VALUES (?,?)',(row[0],row[3]))
                    self.db.execute("UPDATE jr_ingress SET state='RETRY',reason='RECONCILED_SAFE_ACCOUNT_REPLAY' WHERE id=?",(row[0],))
                    self.db.execute('UPDATE jr_inbox SET due=0 WHERE id=?',(row[0],))
            elif row[7]=='PROCESSING':
                with self.db:self.db.execute("UPDATE jr_ingress SET state='UNKNOWN',reason='RECONCILIATION_REQUIRED' WHERE id=?",(row[0],))

    async def canary(self):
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
        return dict(initial=self.initial,completed=completed,remaining=remaining,last_progress=self.last_progress,
          canary_at=self.canary_at,blocked_lanes=blocked,isolated=bool(blocked and independent and time.time()-self.canary_at<10),
          outcomes=dict(self.db.execute('SELECT outcome,count(*) FROM jr_ingress_outcomes GROUP BY outcome')),
          progressing=bool(completed and time.time()-self.last_progress<15))
