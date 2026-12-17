"""Synthetic two-generation timing and 2..100-user exercise, never contacts Telegram."""
import argparse
import asyncio
import contextlib
import importlib.util
import json
import math
from pathlib import Path
import resource
import sqlite3
import sys
import tempfile
import time
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from cryptography.fernet import Fernet
import bot_22_experimental as bot
from journal_runtime import Runtime, Metrics
from qa.test_concurrency import FakeAPI, direct, event
from journal_transport import AsyncTelegram
import httpx


def percentiles(samples):
    samples=sorted(samples)
    return {f'p{p}':samples[min(len(samples)-1,math.ceil(len(samples)*p/100)-1)] for p in (50,95,99)}


async def exercise(users, duration=0, slow=0, native=False):
    with tempfile.TemporaryDirectory() as folder:
        root=Path(folder);keys={}
        class API(FakeAPI):
            def __init__(self):
                super().__init__()
                self.network=AsyncTelegram('SYNTHETIC',bot.ApiError,self.metrics,transport=httpx.MockTransport(self.respond))
            async def call(self,method,**params):
                return await self.network.call(method,**params)
            async def control_call(self,method,**params):
                return await self.network.control_call(method,**params)
            async def close(self):
                await self.network.close()
            async def respond(self,request):
                method=request.url.path.rsplit('/',1)[-1]
                params=json.loads(request.content)
                if params.get('chat_id')==11 and slow:
                    await asyncio.sleep(slow)
                if method not in ('getUpdates','getBusinessConnection'):
                    await asyncio.sleep(.005)
                result=await super().call(method,**params)
                return httpx.Response(200,json={"ok":True,"result":result})
        api=API()
        # A plain replacement avoids MagicMock retaining every key lookup during long soaks.
        with patch.object(bot,'key_for',new=lambda key,path:keys.setdefault(key,Fernet.generate_key())):
            r=Runtime(bot,root/'journal-99.sqlite3',Fernet.generate_key(),99,api)
            task=asyncio.create_task(r.run())
            cpu=time.process_time();started=time.monotonic();ticks=0;max_inbox=0;max_tasks=0;latency=[];observations=[]
            ident=100
            while True:
                stamp=time.monotonic()
                batch=[]
                for owner in range(11,users+11):
                    ident+=1;batch.append(direct(ident,owner,'/version'))
                assert r.ingest(batch)
                before=len(api.sent)
                while len(api.sent)<before+users:
                    count=r.db.execute('SELECT count(*) FROM jr_inbox').fetchone()[0]
                    max_inbox=max(max_inbox,count);max_tasks=max(max_tasks,len(r.tasks))
                    if time.monotonic()-stamp > max(20,slow+10,20+users*0.25):
                        raise RuntimeError('Controlled benchmark timeout')
                    await asyncio.sleep(.01)
                latency.extend(t-stamp for t,_,_ in api.sent[before:])
                ticks+=1
                if not observations or time.monotonic()-started-observations[-1]['elapsed'] >= 10:
                    observations.append(dict(elapsed=time.monotonic()-started,
                        rss_mib=int(Path('/proc/self/statm').read_text().split()[1])*4096/1024**2,
                        open_profiles=sum(len(cache) for cache in r.profiles.all_caches),tasks=len(r.tasks)))
                if time.monotonic()-started>=duration:
                    break
                await asyncio.sleep(.1)
            mixed = None
            if duration == 0 and slow == 0:
                for owner in (() if native else range(11,users+11)):
                    def agree(account,o=owner):
                        with account.store.db:
                            account.store.put(True,'conn',str(o))
                            account.store.put({'mode':'active','cid':str(o),'since':int(time.time())-1,'days':7},'ja_policy',o,9000+o)
                    async with r.owner_locks[owner]:
                        await r.work(owner,agree)
                batch=[]
                for owner in range(11,users+11):
                    for kind,text in [('business_message','synthetic-'+str(owner)),('edited_business_message','edited-'+str(owner)),('deleted_business_messages','')]:
                        ident+=1;batch.append(event(ident,owner,2,kind,text=text,edit_date=int(time.time())))
                stamp=time.monotonic();before=len(api.sent);assert r.ingest(batch)
                max_inbox=max(max_inbox,len(batch))
                while len(api.sent)<before+2*users:
                    max_tasks=max(max_tasks,len(r.tasks))
                    if time.monotonic()-stamp>max(20.0,users*0.35):raise RuntimeError('Mixed load timeout')
                    await asyncio.sleep(.01)
                timings=[t-stamp for t,_,_ in api.sent[before:]]
                mixed=dict(events=3*users,notifications=2*users,seconds=time.monotonic()-stamp,notification_seconds=percentiles(timings))
            elapsed=time.monotonic()-started;cpu=time.process_time()-cpu
            snapshot=r.health()
            r.stopping.set();await task
            db_count=len(list(root.rglob('*.sqlite3')))
            database_bytes=sum(p.stat().st_size for p in root.rglob('*.sqlite3*') if p.is_file() and not p.is_symlink())
            integrity=[]
            for db_path in root.rglob('*.sqlite3'):
                with contextlib.closing(sqlite3.connect(db_path)) as db:
                    integrity.append(db.execute('PRAGMA integrity_check').fetchone()[0])
            return dict(users=users,seconds=elapsed,samples=len(latency),latency_seconds=percentiles(latency),
                        throughput=len(latency)/elapsed,cpu_seconds=cpu,cpu_percent=100*cpu/elapsed,
                        peak_rss_mib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,
                        max_inbox=max_inbox,max_tasks=max_tasks,database_count=db_count,database_bytes=database_bytes,
                        integrity_ok=all(v=='ok' for v in integrity),metrics=snapshot['counts'],internal_latencies=snapshot['latency'],inbox_remaining=snapshot['inbox'],outbox=snapshot.get('outbox'),
                        observations=observations,mixed=mixed,slow_recipient_seconds=slow, other_response_seconds=next((t-started for t,_,p in api.sent if p.get("chat_id")==12),None))


def legacy_baseline(path, delay=1, users=2):
    # Same fake API network delay and command payloads, genuine old account scheduler.
    sys.path.insert(0,str(path))
    spec=importlib.util.spec_from_file_location('baseline242',path/'bot_22_experimental.py')
    previous=importlib.util.module_from_spec(spec);spec.loader.exec_module(previous)
    from journal_accounts import Accounts,Account
    with tempfile.TemporaryDirectory() as folder:
        root=Path(folder);key=Fernet.generate_key()
        profiles={}
        def profile(owner,existing):
            db=sqlite3.connect(root/f'{owner}.db');store=previous.Store(db,key)
            archive=previous.DialogArchive(store,previous.MEDIA,previous.notification,previous.format_time,root)
            from journal_memory import JournalMemory
            store.memory=JournalMemory(store,archive,previous.format_time)
            with db: store.put(owner,'owner')
            return Account(store)
        primary=profile(11,False)
        a=Accounts(primary.store,primary,profile,previous.handle,previous.ApiError,previous.UPDATES[2:])
        with primary.store.db: primary.store.db.execute("INSERT OR IGNORE INTO journal_accounts VALUES (12,0)")
        started=time.monotonic();sent=[]
        def api(method,**params):
            if params.get('chat_id')==11: time.sleep(delay)
            time.sleep(.005);sent.append((time.monotonic(),params['chat_id']))
            return {}
        a.process(direct(101,11,'/version'),api,time.time())
        a.tick(api,lambda *_:None,2)
        # Main polling could only read the second command after the slow send.
        a.process(direct(102,12,'/version'),api,time.time())
        a.tick(api,lambda *_:None,2)
        latency=[stamp-started for stamp,_ in sent]
        a.close()
        return dict(users=users,latency_seconds=percentiles(latency),seconds=time.monotonic()-started,
                    slow_recipient_seconds=delay,other_response_seconds=next(t-started for t,o in sent if o==12))


async def main():
    parser=argparse.ArgumentParser();parser.add_argument('--baseline',type=Path);parser.add_argument('--soak',type=int,default=60)
    parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
    result={'python':sys.version,'load':[await exercise(n) for n in (2,5,10,25,50,100)],
            'soak':await exercise(10,duration=args.soak),'timeout_45':await exercise(2,slow=45)}
    if args.baseline:
        # Execute baseline in another interpreter so imports cannot share candidate modules.
        import subprocess
        code='import sys,json; from pathlib import Path; from qa.benchmark_concurrency import legacy_baseline; print(json.dumps(legacy_baseline(Path(sys.argv[1]))))'
        value=subprocess.check_output([sys.executable,'-c',code,str(args.baseline)],text=True)
        result['baseline']=json.loads(value)
        result['same_delay_candidate']=await exercise(2,slow=1)
    args.output.write_text(json.dumps(result,indent=2))
    print(json.dumps(result,indent=2))

if __name__=='__main__': asyncio.run(main())
