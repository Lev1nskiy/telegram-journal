"""Неизменённый baseline: настоящий asyncio/SQLite, синтетический Telegram, реальный SIGTERM."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch


async def child(args):
    sys.path.insert(0,str(args.source))
    from cryptography.fernet import Fernet
    import bot_22_experimental as bot
    from journal_runtime import Runtime,Metrics
    class API:
        def __init__(self):self.metrics=Metrics();self.polls=0;self.sent=[]
        async def call(self,method,**values):
            if method=='getUpdates':self.polls+=1;await asyncio.sleep(.05);return []
            if method=='getBusinessConnection':
                cid=values['business_connection_id'];owner=int(cid.split('-')[0])
                return {'id':cid,'user':{'id':owner},'user_chat_id':owner,'is_enabled':True}
            self.sent.append(method);return {'message_id':999}
        async def close(self):pass
    root=args.fixture;key=Fernet.generate_key();(root/'key').write_bytes(key)
    with sqlite3.connect(root/'journal-99.sqlite3') as db:
        s=bot.Store(db,key)
        with db:s.put(11,'owner')
    keys={};api=API()
    with patch.object(bot,'key_for',new=lambda ident,path:keys.setdefault(ident,Fernet.generate_key())):
        runtime=Runtime(bot,root/'journal-99.sqlite3',key,99,api)
        with runtime.db:runtime.db.execute('INSERT OR IGNORE INTO journal_accounts VALUES (22,0)')
        runtime.existing_owners.discard(22)
        for owner in (11,22):
            def setup(account,o=owner):
                s=account.store
                with s.db:s.archive.access.remember({'id':str(o),'user':{'id':o},'user_chat_id':o,'is_enabled':True},time.time())
            await runtime.work(owner,setup)
        runtime.existing_owners.add(22);runtime.broadcast.admins=frozenset((11,22))
        loop=asyncio.get_running_loop();loop.add_signal_handler(signal.SIGTERM,runtime.stopping.set)
        now=int(time.time());updates=[]
        def callback(ident,owner):
            return {'update_id':ident,'callback_query':{'id':'synthetic-'+str(ident),'from':{'id':owner},
                'data':f'jbm:{owner}:refresh:0','message':{'chat':{'id':owner,'type':'private'},'message_id':10,
                'from':{'id':99,'is_bot':True},'date':now}}}
        def command(ident,owner):return {'update_id':ident,'message':{'chat':{'id':owner,'type':'private'},'from':{'id':owner},'text':'/version','date':now}}
        updates=[callback(101,11)]+[command(i,11) for i in range(102,111)]
        if args.case=='two_admins':updates += [callback(111,22)]+[command(i,22) for i in range(112,116)]
        else:
            updates += [{'update_id':i,'business_message':{'business_connection_id':'11','chat':{'id':9011,'type':'private'},'from':{'id':9011},'date':now,
                         'message_id':i,'text':'Синтетическое событие'}} for i in range(111,116)]
        assert runtime.ingest(updates,observed=time.time()-300)
        run=asyncio.create_task(runtime.run());await asyncio.sleep(1.2)
        health=runtime.health()
        rows=runtime.db.execute('SELECT count(*),sum(attempts),count(DISTINCT lane) FROM jr_inbox').fetchone()
        report=dict(format=1,source_commit=subprocess.check_output(['git','-C',str(args.source),'rev-parse','HEAD'],text=True).strip(),
            case=args.case,baseline_expected='FAIL',remaining=rows[0],attempts=rows[1],lanes=rows[2],
            handlers=len(runtime.handling),polls=api.polls,heartbeat_age=time.time()-runtime.heartbeat,healthy=health['healthy'],
            locked_profiles=sum(lock.locked() for lock in runtime.owner_locks.values()),
            synthetic_only=True,production='NOT_TOUCHED')
        args.output.write_text(json.dumps(report),encoding='utf-8')
        await run


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--source',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--case',choices=('same_owner_lanes','two_admins'),default='two_admins');p.add_argument('--fixture',type=Path);p.add_argument('--child',action='store_true');args=p.parse_args()
    if args.child:asyncio.run(child(args));return
    args.output.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory() as folder:
        root=Path(folder);report_path=root/'observed.json'
        proc=subprocess.Popen([sys.executable,__file__,'--child','--source',str(args.source),'--output',str(report_path),'--fixture',str(root),'--case',args.case],stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
        try:
            deadline=time.monotonic()+30
            while not report_path.exists() and proc.poll() is None and time.monotonic()<deadline:time.sleep(.05)
            if not report_path.exists():raise RuntimeError('Baseline child failed: '+proc.stderr.read().decode()[-1200:])
            report=json.loads(report_path.read_text());assert report['remaining']==15 and report['attempts']==0 and report['lanes']==2
            assert report['polls']>5 and report['heartbeat_age']<1 and not report['healthy']
            start=time.monotonic();proc.send_signal(signal.SIGTERM)
            try:proc.wait(timeout=2);report['sigterm']='EXITED'
            except subprocess.TimeoutExpired:report['sigterm']='STALLED';proc.kill();proc.wait(timeout=5)
            report['sigterm_observed_seconds']=time.monotonic()-start
            assert report['sigterm']=='STALLED'
            with sqlite3.connect(root/'journal-99.sqlite3') as db:
                assert db.execute('PRAGMA integrity_check').fetchone()==('ok',)
                report['durable_after_kill']=db.execute('SELECT count(*) FROM jr_inbox').fetchone()[0]
            assert report['durable_after_kill']==15
            report.update(reproduction='PASS',production_trigger='NOT_CONFIRMED; source-level defect reproduced, no private production payload inspected')
            args.output.write_bytes((json.dumps(report,ensure_ascii=False,indent=2)+'\n').encode());print('INCIDENT_BASELINE_RESULT '+json.dumps(report),flush=True)
        finally:
            if proc.poll() is None:proc.kill();proc.wait()


if __name__=='__main__':main()
