"""Синтетическая очередь с настоящими методами отбора, отправки и восстановления."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import sys
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
if os.name=="nt":
    from qa.local_qa_2511 import windows_import_compat
    windows_import_compat()
import resource
from qa.test_broadcast_247 import CampaignTest, BroadcastManager, bot
from journal_screen import build


async def run(n):
    start=time.perf_counter()
    cpu=time.process_time()
    case=CampaignTest()
    m,profiles,calls,errors=case.fixture(n)
    db=m.db
    accepted=set()
    retries=[]
    samples=[]
    statements=0
    def trace(_):
        nonlocal statements
        statements+=1
    db.set_trace_callback(trace)
    async def transport(method,**kwargs):
        recipient=kwargs["chat_id"]
        if recipient==1 and not retries:
            retries.append(1)
            raise bot.ApiError(429,retry=1)
        if recipient==2:raise bot.ApiError(403,category="private_chat_unavailable")
        assert recipient not in accepted
        accepted.add(recipient)
        return dict(message_id=100,chat={"id":recipient})
    m.runtime.api.call=transport
    ident=m.create(99)["id"]
    m.content(99,ident,{"text":"Обновление\n"+"Тестовая публикация. "*30})
    await m.preview(99,ident)
    await m.confirm(99,ident,m.get(99,ident)["revision"])
    depth=m.stats(99,ident)["total"]
    assert depth==n
    for i in range(n):
        if i==n//2:
            m=BroadcastManager(m.runtime,{99})
        if i%max(1,n//100)==0:
            t=time.perf_counter()
            build(m.store,99,123,"sendMessage",dict(chat_id=99,text="Меню",_screen={"section":"start"}))
            samples.append((time.perf_counter()-t)*1000)
        await m.step()
        if i==0:
            status,due=db.execute("select status,due from jb_deliveries where recipient=1").fetchone()
            assert status=="RETRY" and due>time.time()
        await asyncio.sleep(0)
    due=db.execute("select due from jb_deliveries where recipient=1").fetchone()[0]
    await asyncio.sleep(max(0,due-time.time()+.01))
    await m.step()
    stats=m.stats(99,ident)
    assert stats['counts']=={'API_ACCEPTED':n-1,'FAILED':1} and stats['retries']==1
    assert len(accepted)==n-1 and db.execute("pragma integrity_check").fetchone()==("ok",)
    size=db.execute("pragma page_count").fetchone()[0]*db.execute("pragma page_size").fetchone()[0]
    case.doCleanups()
    return dict(recipients=n,seconds=round(time.perf_counter()-start,3),cpu_s=round(time.process_time()-cpu,3),
                rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,sqlite_bytes=size,statements=statements,
                queue_peak=depth,accepted=len(accepted),failed=1,retries=1,duplicates=0,
                menu_max_ms=round(max(samples),3),menu_mean_ms=round(sum(samples)/len(samples),3))


async def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    rows=[]
    for n in (10,100,1000,10000):
        rows.append(await run(n))
        print(rows[-1],flush=True)
    args.output.write_text(json.dumps(dict(scope="SYNTHETIC_OFFLINE",result="PASS",rows=rows),indent=2),encoding="utf-8")


if __name__=="__main__":
    asyncio.run(main())

