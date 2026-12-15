"""Бюджет RPC общий для двух рабочих задач. Не является лимитом Telegram."""
import asyncio
import math
import time


class Pacer:
    def __init__(self):
        self.lock=asyncio.Lock()
        self.next=0.

    async def acquire(self):
        async with self.lock:
            await asyncio.sleep(max(0,self.next-time.monotonic()))
            self.next=time.monotonic()+0.5


def interval(data, profiles, backlog, load):
    # Половина бюджета RPC оставлена под авторизацию, повторные страницы и пики.
    cost=max(1,data.get('calls',1))
    fair=math.ceil(cost*max(1,profiles))
    quiet=min(3,data.get('quiet',0))
    base=90 if data.get("active") else 180
    if data.get("snapshots"):quiet=min(quiet,1 if base==90 else 0)
    pressure=max(1,load/2,1+backlog/max(1,profiles))
    return math.ceil(max(fair,base*2**quiet)*min(4,pressure))


async def catalog(client, data, allowed, now):
    from telethon import functions, types
    from tools.story_insights import Incomplete
    peer=types.InputPeerSelf()
    if not allowed():raise Incomplete
    response=await client(functions.stories.GetPeerStoriesRequest(peer=peer))
    if not isinstance(response.stories.peer,types.PeerUser) or response.stories.peer.user_id!=data['owner']:
        raise Incomplete
    items={}
    def add(s,kind):
        if not isinstance(s,types.StoryItem) or not s.out or not s.expire_date:return
        if type(s.id)!=int or s.id<=0:raise Incomplete
        expiry=int(s.expire_date.timestamp())
        if kind=='active' and expiry<=now:return
        if expiry<=now and not getattr(s.views,'has_viewers',False):return
        if 'premium' in data and s.views is None:return
        if s.views is not None and not getattr(s.views,'has_viewers',False):return
        items.setdefault(s.id,(s,kind))
    for s in response.stories.stories:add(s,'active')
    data['active']=len(items)
    # Старые записи допускаются только после проверки типа аккаунта через get_me.
    if 'premium' in data:
        for kind,method in [('profile',functions.stories.GetPinnedStoriesRequest),
                            ('archive',functions.stories.GetStoriesArchiveRequest)]:
            if not allowed():raise Incomplete
            cursor=data.get(kind+'_cursor',0)
            page=await client(method(peer=peer,offset_id=cursor,limit=50))
            if type(page.count)!=int or page.count<len(page.stories):raise Incomplete
            for s in page.stories:
                add(s,'pinned' if s.id in (getattr(page,'pinned_to_top',None) or []) else kind)
            ids=[s.id for s in page.stories if type(s.id)==int and s.id>0]
            nxt=min(ids) if len(ids)==50 else 0
            data[kind+'_cursor']=nxt if not cursor or nxt<cursor else 0
    return items
