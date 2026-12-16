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
    # Локальный бюджет, не обещание лимита со стороны Telegram.
    profiles=max(1,profiles)
    # Ограничитель уже распределил затраты текущего обхода между исполнителями.
    # Не добавляем второй раз ожидание очереди и стоимость завершённых RPC.
    cost=max(1,data.get("calls",1))
    fair=math.ceil(cost*profiles/1.6-data.get("spent",0))
    active=data.get("active",0)
    quiet=min(3,data.get("quiet",0))
    base=(8 if data.get("event") or data.get("pending") else
          12+min(18,2*active) if active else 45)
    if data.get("pending") or data.get("event"):
        quiet=0
    if data.get("pending"):
        # Продолжение начатого обхода не запускает новый массовый опрос.
        fair=min(fair,8+math.ceil(math.sqrt(profiles)))
    pressure=max(1,load/2,1+backlog/profiles)
    return math.ceil(max(fair,base*2**quiet)*min(4,pressure))


def retry(failures,wait=0):
    return max(15*2**min(6,max(0,failures-1)),math.ceil(wait)+2)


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
        if 'premium' in data and s.views is None and kind!='active':return
        if s.views is not None and not getattr(s.views,'has_viewers',False):return
        items.setdefault(s.id,(s,kind))
    for s in response.stories.stories:add(s,'active')
    data['active']=len(items)
    data['more_catalog']=False
    # Старые записи допускаются только после проверки типа аккаунта через get_me.
    if 'premium' in data:
        for kind,method in [('profile',functions.stories.GetPinnedStoriesRequest),
                            ('archive',functions.stories.GetStoriesArchiveRequest)]:
            if not allowed():raise Incomplete
            if data.get(kind+'_done'):
                continue
            cursor=data.get(kind+'_cursor',0)
            page=await client(method(peer=peer,offset_id=cursor,limit=50))
            if type(page.count)!=int or page.count<len(page.stories):raise Incomplete
            for s in page.stories:
                add(s,'pinned' if s.id in (getattr(page,'pinned_to_top',None) or []) else kind)
            ids=[s.id for s in page.stories if type(s.id)==int and s.id>0]
            if len(ids)!=len(page.stories) or len(set(ids))!=len(ids):
                raise Incomplete
            # Telegram вправе вернуть короткую страницу до конца списка.
            total=data.get(kind+'_total',0)+len(ids)
            if not ids and total<page.count:
                raise Incomplete
            nxt=min(ids) if ids and total<page.count else 0
            data[kind+'_total']=total
            data[kind+'_done']=not nxt
            if nxt and cursor and nxt>=cursor:raise Incomplete
            data[kind+'_cursor']=nxt
            data['more_catalog'] |= bool(nxt)
    return items
