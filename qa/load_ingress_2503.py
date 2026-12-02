"""318/1000/10000 реальных archive ingress и одновременные служебные команды."""
import argparse
import asyncio
import json
import os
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
from journal_runtime import Runtime
from qa.test_concurrency import FakeAPI,direct,event


async def exercise(size):
    with tempfile.TemporaryDirectory() as folder:
        keys={};api=FakeAPI()
        with patch.object(bot,'key_for',side_effect=lambda ident,path:keys.setdefault(ident,Fernet.generate_key())):
            r=Runtime(bot,Path(folder)/'journal-99.sqlite3',Fernet.generate_key(),99,api)
            with r.db:
                for owner in (11,22,33,44,55):r.db.execute('INSERT INTO journal_accounts VALUES (?,0)',(owner,))
            for owner in (11,22,33,44,55):
                def prepare(a,o=owner):
                    st=a.store;now=int(time.time())
                    with st.db:
                        st.archive.access.remember({'id':str(o),'user':{'id':o},'user_chat_id':o,'is_enabled':True},now)
                        st.put({'mode':'active','cid':str(o),'since':now-10,'days':30},'ja_policy',o,9000+o)
                await r.work(owner,prepare)
            task=asyncio.create_task(r.run());started=time.monotonic();latencies=[]
            try:
                batch=[event(1000+n,(11,22,33,44,55)[n%5],1000+n,text='Синтетический источник журнала') for n in range(size)]
                assert r.ingest(batch)
                # Атомарно заполняем до configured capacity, control принимается после освобождения слота.
                for i,name in enumerate(('/version','/runtime_status','/help')):
                    deadline=time.monotonic()+10
                    while not r.ingest([direct(1000+size+i,11,name)]):
                        assert time.monotonic()<deadline;await asyncio.sleep(.01)
                    begin=time.monotonic();before=len(api.sent)
                    while not any(p.get('chat_id')==11 and ('Journal' in p.get('text','') or name=='/help' and 'search' in p.get('text','')) for _,_,p in api.sent[before:]):
                        assert time.monotonic()-begin<3, 'CONTROL_P95_EXCEEDED';await asyncio.sleep(.01)
                    latencies.append(time.monotonic()-begin)
                deadline=started+max(30,size/20)
                while r.db.execute('SELECT count(*) FROM jr_inbox').fetchone()[0]:
                    assert time.monotonic()<deadline,'INGRESS_LOAD_STALLED';await asyncio.sleep(.02)
                archived=0
                for owner in (11,22,33,44,55):archived+=await r.work(owner,lambda a:a.store.db.execute('SELECT count(*) FROM ja_versions').fetchone()[0])
                assert archived==size,(archived,size)
                elapsed=time.monotonic()-started
                assert size/elapsed>=20
                return {'result':'PASS','events':size,'archived':archived,'seconds':elapsed,'events_per_second':size/elapsed,'control_p95_seconds':sorted(latencies)[-1],
                    'peak_rss_mib':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,'source':'archive transaction, encrypted SQLite, index jobs; HTTP mock'}
            finally:
                r.stopping.set();await task
                for path in Path(folder).rglob('*.sqlite3'):
                    with sqlite3.connect(path) as db:assert db.execute('PRAGMA integrity_check').fetchone()==('ok',)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    results=[asyncio.run(exercise(n)) for n in (318,1000,10000)]
    a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(results))
