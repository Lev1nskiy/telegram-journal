"""Нагрузка на чтение собственных историй с локальным транспортом Telethon."""
import asyncio, json, os, sys,time,tracemalloc
from pathlib import Path
from datetime import datetime,timezone,timedelta
from types import SimpleNamespace as NS
sys.path.insert(0,os.getcwd())
from story_service import inspect_stories
from story_schedule import Pacer
from story_bridge import Vault
from telethon import types,functions
async def run():
    clock=datetime.now(timezone.utc)
    vault=Vault(':memory:',os.urandom(32),99)
    gate=Pacer()
    workers=asyncio.Semaphore(2)
    calls=[]
    async def profile(owner):
        data={'owner':owner,'premium':True,'mode':'watch','epoch':str(owner)}
        async def rpc(req):
            await gate.acquire()
            calls.append(time.monotonic())
            if isinstance(req,functions.stories.GetPeerStoriesRequest):
                stories=[types.StoryItem(i,clock,clock+timedelta(days=1),None,out=True,views=NS(has_viewers=True)) for i in range(1,4)]
                return NS(stories=NS(peer=types.PeerUser(owner),stories=stories))
            if isinstance(req,functions.stories.GetStoryViewsListRequest):
                start=int(req.offset or 0)
                ids=[owner*10000+req.id*1000+i for i in range(start,start+100)]
                return NS(count=200,views=[types.StoryView(i,clock) for i in ids],users=[types.User(i,first_name='Test') for i in ids],next_offset='100' if not start else None)
            return NS(stories=[],count=0)
        async with workers:
            assert not await inspect_stories(rpc,data,lambda:True)
            vault.put(data)
            stored=vault.get(owner)
            assert len(stored['snapshots'])==3 and all(len(s['seen'])==200 and all(v[0]//10000==owner for v in s['seen']) for s in stored['snapshots'].values())
    tracemalloc.start()
    start=time.monotonic()
    cpu=time.process_time()
    await asyncio.gather(*(profile(o) for o in range(1,7)))
    elapsed=time.monotonic()-start
    print(json.dumps(dict(transport='synthetic',profiles=6,stories=18,views=3600,requests=len(calls),
        peak_in_second=max(sum(0<=t-s<1 for t in calls) for s in calls),mean=(len(calls)-1)/(calls[-1]-calls[0]),
        wall_sec=elapsed,cpu_sec=time.process_time()-cpu,peak_python_bytes=tracemalloc.get_traced_memory()[1],
        restored_encrypted_profiles=6,cross_owner_mixups=0,live=False),indent=2))
asyncio.run(run())