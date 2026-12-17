"""Независимое аварийное оповещение: read-only профили, отдельный root ledger.

Никаких getUpdates, cursor, рабочих outbox/locks/моделей. Реальная отправка
требует отдельного явного подтверждения оператора; preview/dry-run не отправляют.
"""
import argparse
import base64
import contextlib
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import sys
import time
from types import SimpleNamespace

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from broadcast_audience import profile_facts
from journal_access import valid_connection

INCIDENT='⚠️ Telegram Journal\n\nВ работе сервиса обнаружены технические неполадки. Некоторые функции и уведомления временно недоступны.\n\nВедутся работы по восстановлению.\n\nДо отдельного уведомления не полагайтесь на автоматические функции и напоминания бота.'
RECOVERY='✅ Telegram Journal\n\nРаботоспособность сервиса восстановлена.\n\nВыпущено аварийное обновление, устраняющее зависание обработки событий.\n\nАвтоматические функции и напоминания снова доступны.'


def root_path(path):
    for part in [*reversed(path.parents),path]:
        info=part.lstat()
        if info.st_uid!=0 or info.st_mode&0o022 or stat.S_ISLNK(info.st_mode):raise ValueError('UNTRUSTED_OPERATOR_PATH')


def secret(path,uid):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,'rb') as stream:
        info=os.fstat(stream.fileno())
        parent=path.parent.lstat()
        # Старый key_for создавал 0644 внутри закрытого 0700 каталога.
        # Это существующий защищённый механизм; token-файлы всё ещё требуют 0600.
        private_key=(path.parent.name=='.telegram-journal-keys' and not stat.S_ISLNK(parent.st_mode)
                     and parent.st_uid in (0,uid) and not parent.st_mode&0o077)
        unsafe_permissions=info.st_mode&0o022 or info.st_mode&0o077 and not private_key
        if not stat.S_ISREG(info.st_mode) or info.st_uid not in (0,uid) or unsafe_permissions or info.st_size>4096:
            raise ValueError('UNSAFE_CREDENTIAL_FILE')
        return stream.read(4097).strip()


class ReadStore:
    def __init__(self,path,key):
        from cryptography.fernet import Fernet
        if path.is_symlink() or not path.is_file():raise ValueError('PROFILE_UNAVAILABLE')
        self.db=sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=2)
        self.db.execute('PRAGMA query_only=ON')
        self.cipher=Fernet(key);self.index_key=hmac.digest(base64.urlsafe_b64decode(key),b'index-v1','sha256')
    def get(self,*args):
        key=hmac.digest(self.index_key,json.dumps(args).encode(),hashlib.sha256)
        row=self.db.execute('SELECT v FROM state WHERE k=? AND (expires_at IS NULL OR expires_at>?)',(key,int(time.time()))).fetchone()
        return json.loads(self.cipher.decrypt(row[0])) if row else None
    def close(self):self.db.close()


class Ledger:
    def __init__(self,path):
        self.db=sqlite3.connect(path)
        self.db.execute('CREATE TABLE IF NOT EXISTS deliveries(incident TEXT,kind TEXT,recipient INTEGER,digest TEXT,state TEXT,code INTEGER,updated REAL,PRIMARY KEY(incident,kind,recipient))')
        with self.db:self.db.execute("UPDATE deliveries SET state='UNKNOWN_DELIVERY' WHERE state='SENDING'")
    def claim(self,incident,kind,owner,text):
        digest=hashlib.sha256(text.encode()).hexdigest()
        with self.db:
            old=self.db.execute('SELECT digest,state FROM deliveries WHERE incident=? AND kind=? AND recipient=?',(incident,kind,owner)).fetchone()
            if old:
                if old[0]!=digest:raise ValueError('INCIDENT_CONTENT_CONFLICT')
                if old[1]!='RATE_LIMITED':return False
            self.db.execute("INSERT OR REPLACE INTO deliveries VALUES (?,?,?,?,'SENDING',NULL,?)",(incident,kind,owner,digest,time.time()))
        return True
    def finish(self,incident,kind,owner,state,code=None):
        with self.db:self.db.execute('UPDATE deliveries SET state=?,code=?,updated=? WHERE incident=? AND kind=? AND recipient=?',(state,code,time.time(),incident,kind,owner))
    def report(self,incident):
        return dict(self.db.execute('SELECT state,count(*) FROM deliveries WHERE incident=? GROUP BY state',(incident,)))
    def close(self):self.db.close()


def send_one(client,token,chat,text):
    # Никогда не выводим исключение HTTP: URL содержит секрет.
    payload={'chat_id':chat,'text':text,'protect_content':True}
    try:
        from journal_icons import IconDispatch
        styled=IconDispatch.configured().compose({'chat_id':chat,'text':text})
        if isinstance(styled,dict):
            payload.update({k:v for k,v in styled.items() if k!='chat_id'})
    except Exception:
        pass
    try:
        response=client.post('https://api.telegram.org/bot'+token+'/sendMessage',json=payload,timeout=15)
        result=response.json()
        if not isinstance(result,dict):raise ValueError('INVALID_RESPONSE')
    except Exception:return 'UNKNOWN_DELIVERY',None
    if response.status_code==200 and result.get('ok') is True:return 'API_ACCEPTED',200
    code=result.get('error_code',response.status_code)
    if code==429:return 'RATE_LIMITED',429
    if code==403:return 'BOT_BLOCKED',403
    if code==400:return 'REJECTED',400
    return 'UNKNOWN_DELIVERY',code if type(code) is int else None


def live_connection(client,token,facts,owner):
    for cid in facts.get('connections',[]):
        try:
            response=client.post('https://api.telegram.org/bot'+token+'/getBusinessConnection',json={'business_connection_id':cid},timeout=8)
            value=response.json()
            if value.get('ok') is True and valid_connection(value.get('result'),cid,owner) and value['result']['is_enabled']:return True
        except Exception:pass
    return False


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('mode',choices=('preview','dry-run','incident','recovery','status','report'))
    p.add_argument('--app',type=Path,default=Path('/opt/telegram-journal/app'))
    p.add_argument('--bot-id',type=int,required=True)
    p.add_argument('--incident-id',required=True)
    p.add_argument('--confirm-send',help='Должно точно совпасть с incident-id')
    p.add_argument('--confirm-recovery',action='store_true',help='Оператор отдельно проверил устойчивое восстановление')
    a=p.parse_args()
    if os.geteuid()!=0:raise ValueError('ROOT_OPERATOR_REQUIRED')
    root_path(Path(__file__).resolve());root_path(Path(sys.executable).resolve())
    if not re.fullmatch(r'[a-zA-Z0-9_-]{1,80}',a.incident_id) or a.bot_id<=0:raise ValueError('INVALID_INCIDENT_OR_BOT')
    sending=a.mode in ('incident','recovery')
    if sending and (a.confirm_send!=a.incident_id or a.mode=='recovery' and not a.confirm_recovery):raise ValueError('EXPLICIT_OPERATOR_CONFIRMATION_REQUIRED')
    folder=Path('/var/lib/telegram-journal-emergency')
    if not folder.exists():folder.mkdir(mode=0o700)
    root_path(folder)
    if folder.stat().st_mode&0o077:raise ValueError('PRIVATE_LEDGER_REQUIRED')
    import fcntl
    lock=os.open(folder/'operator.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except OSError:raise ValueError('ANOTHER_OPERATOR_RUNNING') from None
    path=folder/'delivery.sqlite3'
    if not path.exists():os.close(os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600))
    root_path(path)
    if path.stat().st_mode&0o077:raise ValueError('PRIVATE_LEDGER_REQUIRED')
    ledger=Ledger(path)
    try:
        if a.mode in ('status','report'):
            print(json.dumps({'incident':a.incident_id,'delivery':ledger.report(a.incident_id),'API_ACCEPTED':'Telegram принял запрос; это не подтверждение прочтения'},ensure_ascii=False));return
        from ops.backup_application import service_context
        import pwd
        environment,_=service_context('telegram-journal.service',a.app.resolve())
        uid=pwd.getpwnam('journal').pw_uid
        key_dir=Path(environment.get('HOME') or pwd.getpwnam('journal').pw_dir)/'.telegram-journal-keys'
        central_path=a.app/f'journal-{a.bot_id}.sqlite3'
        with contextlib.closing(ReadStore(central_path,secret(key_dir/f'{a.bot_id}.key',uid))) as central:
            primary=central.get('owner');owners=[v[0] for v in central.db.execute('SELECT user_id FROM journal_accounts ORDER BY user_id LIMIT 10001')]
        if len(owners)>10000:raise ValueError('AUDIENCE_BUDGET_EXCEEDED')
        def facts_for(owner):
            if type(owner) is not int or owner<=0:raise ValueError('PROFILE_UNAVAILABLE')
            ident=str(a.bot_id) if owner==primary else f'{a.bot_id}-{owner}'
            path=central_path if owner==primary else a.app/f'accounts-{a.bot_id}'/f'journal-{ident}.sqlite3'
            with contextlib.closing(ReadStore(path,secret(key_dir/(ident+'.key'),uid))) as store:
                return profile_facts(SimpleNamespace(store=store),'service',owner)
        text=RECOVERY if a.mode=='recovery' else INCIDENT
        eligible=[];excluded=0
        for owner in owners:
            try:facts=facts_for(owner)
            except Exception:excluded+=1;continue
            if facts['eligible'] and facts['private_chat_id']==owner:eligible.append(owner)
            else:excluded+=1
        print(json.dumps({'mode':a.mode,'incident':a.incident_id,'eligible':len(eligible),'excluded':excluded,'text':text,'sending':sending},ensure_ascii=False))
        if not sending:return
        token=environment.get('BOT_TOKEN') or secret(a.app/'.bot-token',uid).decode()
        import httpx
        with httpx.Client(follow_redirects=False, trust_env=False) as client:
            for owner in eligible:
                try:facts=facts_for(owner)
                except Exception:continue
                if not facts['eligible'] or facts['private_chat_id']!=owner or not live_connection(client,token,facts,owner):continue
                # Последняя проверка preferences после сетевого GET, перед фактической отправкой.
                try:facts=facts_for(owner)
                except Exception:continue
                if not facts['eligible'] or facts['private_chat_id']!=owner:continue
                if ledger.claim(a.incident_id,a.mode,owner,text):
                    state,code=send_one(client,token,owner,text);ledger.finish(a.incident_id,a.mode,owner,state,code);time.sleep(1)
        print(json.dumps({'incident':a.incident_id,'delivery':ledger.report(a.incident_id)},ensure_ascii=False))
    finally:ledger.close();os.close(lock)


if __name__=='__main__':
    try:main()
    except Exception as exc:
        # Только фиксированные коды/тип, без traceback и сообщения HTTP/SQLite.
        code=str(exc) if isinstance(exc,ValueError) and re.fullmatch('[A-Z_]+',str(exc)) else type(exc).__name__
        print('EMERGENCY_NOTIFY_FAILED '+code,file=sys.stderr);raise SystemExit(1)
