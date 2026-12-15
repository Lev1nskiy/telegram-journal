"""Матрица обработки. Задержки сети моделируются отдельно от времени CPU."""
import asyncio, json, math, os, sys, time, statistics, tempfile
from pathlib import Path
from datetime import datetime, timezone, timedelta
from types import SimpleNamespace as N
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from telethon import types as t, functions
from story_bridge import Vault
from story_service import inspect_stories
from story_schedule import interval
from morning_wishes import wish
import psutil


def metrics(values):
    values=sorted(values)
    return dict(mean=statistics.mean(values),p95=values[math.ceil(.95*len(values))-1],maximum=max(values))


async def case(n,profiles):
    proc=psutil.Process()
    now=datetime.now(timezone.utc)
    clock=time.monotonic()
    cpu=time.process_time()
    ids=list(range(n,0,-1))
    seen=set()
    times=[]
    cost=[]
    rss=[proc.memory_info().rss]
    concurrent=[]
    requests=0
    run=True
    async def pulse():
        while run:
            start=time.monotonic()
            wish(len(concurrent)%10100)
            await asyncio.sleep(0)
            concurrent.append(time.monotonic()-start)
    task=asyncio.create_task(pulse())
    workers=asyncio.Semaphore(2)
    async def profile(owner):
        state=dict(owner=owner,premium=True,mode='watch',epoch=str(owner))
        def item(i):
            return t.StoryItem(i,now-timedelta(days=2),now+timedelta(seconds=600 if i==1 else -600),
                               None,out=True,views=N(has_viewers=True))
        async def rpc(req):
            nonlocal requests
            requests+=1
            state["calls"]+=1
            await asyncio.sleep(0)
            if isinstance(req,functions.stories.GetPeerStoriesRequest):
                return N(stories=N(peer=t.PeerUser(owner),stories=[item(1)]))
            if isinstance(req,functions.stories.GetStoryViewsListRequest):
                assert (owner,req.id) not in seen
                seen.add((owner,req.id))
                times.append(time.monotonic()-clock)
                cost.append((requests-1)/2)
                return N(count=1,views=[t.StoryView(owner,now)],users=[t.User(owner,first_name="QA")],next_offset=None)
            page=[x for x in ids if not req.offset_id or x<req.offset_id][:req.limit]
            return N(count=n,stories=[item(i) for i in page],pinned_to_top=[n])
        for _ in range(n+2):
            async with workers:
                state["calls"]=0
                assert not await inspect_stories(rpc,state,lambda:True)
                assert not state["pause"]
                state['planned']=interval(state,profiles,0,0)
                vault.put(state)
                state=vault.get(owner)
                rss.append(proc.memory_info().rss)
            if not state['pending']:
                assert state['cycle_size']==n and len(state['snapshots'])==n
                return
        raise AssertionError("Нет прогресса")
    with tempfile.TemporaryDirectory() as tmp:
        vault=Vault(Path(tmp)/'profiles.sqlite',os.urandom(32),22)
        try:
            await asyncio.gather(*(profile(o+1) for o in range(profiles)))
        finally:
            run=False
            await task
            vault.db.close()
    assert len(seen)==profiles*n
    return dict(profiles=profiles,stories_per_profile=n,covered=len(seen),mock_rpc=requests,
                elapsed=time.monotonic()-clock,cpu_sec=time.process_time()-cpu,rss_max=max(rss),
                local_completion_sec=metrics(times),rpc_only_at_2_per_sec=metrics(cost),
                concurrent_wish_turn_sec=metrics(concurrent))


async def main():
    cases=[await case(n,p) for n in (1,8,10,25,50,100,500) for p in (1,5,10,25,50)]
    print(json.dumps(dict(live=False,real_telegram_calls=0,cases=cases),indent=2))


if __name__=="__main__":
    asyncio.run(main())
