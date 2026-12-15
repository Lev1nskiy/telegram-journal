"""Фоновый обработчик личных историй в процессе Journal."""
import asyncio
import base64
import io
import json
import os
from pathlib import Path
import re
import sys
import time
from datetime import datetime, timezone

from story_bridge import Vault
from tools.story_insights import snapshot, Incomplete, clean

REVOKE = "Откройте Telegram → Настройки → Устройства. Завершите сеанс Journal Story Insights, если он ещё виден."
MAX_ROWS = 1200


def configure(runtime):
    directory = os.getenv("CREDENTIALS_DIRECTORY")
    if not directory or not (Path(directory)/"journal-story").exists():
        return None
    config = json.loads((Path(directory)/"journal-story").read_bytes())
    if not (type(config["api_id"]) is int and config["api_id"] > 0 and
            re.fullmatch("[0-9a-f]{32}", config["api_hash"])):
        raise ValueError("STORY_CONFIG")
    key = base64.b64decode(config["key"], validate=True)
    root = Path("/var/lib/telegram-journal-stories")
    if root.is_symlink() or root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o077:
        raise PermissionError("STORY_STORAGE")
    import segno
    import telethon
    if (root/"profiles.sqlite").is_symlink():
        raise PermissionError("STORY_PATH")
    vault = Vault(root/"profiles.sqlite", key, runtime.bot_id)
    return Service(runtime, vault, config["api_id"], config["api_hash"])


def notice(story, row, now):
    uid, name, username, viewed = row
    safe = re.sub(r"[^\w \-]", "", name).strip() or "Имя недоступно"
    link = "\nhttps://t.me/"+username if re.fullmatch(r"[a-zA-Z0-9_]{1,32}", username) else ""
    def stamp(ts):
        return datetime.fromtimestamp(ts, timezone.utc).strftime("%d.%m.%Y %H:%M UTC")
    return (f"История №{story} · запись больше не видна\n{safe} · ID {uid}{link}\n"
            f"Просмотр — {stamp(viewed) if viewed else 'время недоступно'}\n"
            f"Обнаружено — {stamp(now)}\nЗаписи нет в двух полных списках подряд. Причина неизвестна.")


def compare(old, rows, now, expiry, *, max_age=360):
    previous = old if old and 0 <= now-old["at"] <= max_age and old["expiry"] == expiry else {}
    current = [[v.user_id, clean(v.name), v.username, int(v.viewed.timestamp()) if v.viewed else 0]
               for v in rows.values()]
    missing = [v for v in previous.get("seen", []) if v[0] not in rows]
    absent = [v for v in previous.get("missing", []) if v[0] not in rows]
    return dict(seen=current, missing=missing, at=now, expiry=expiry), absent


async def inspect_stories(client, data, allowed):
    from telethon import functions, types
    peer = types.InputPeerSelf()
    from story_schedule import catalog
    found = await catalog(client,data,allowed,time.time())
    stories = [item for item,kind in found.values()]
    now = int(time.time())
    cache, notices = {}, []
    max_age=min(3600,max(360,data.get("planned",0)+60))
    budget = MAX_ROWS
    incomplete = False
    # Циклическое распределение длинных списков историй между проверками.
    stories.sort(key=lambda s:s.id)
    pos = data.get("cursor",0) % max(len(stories),1)
    ordered = stories[pos:] + stories[:pos]
    scanned = 0
    for item in ordered[:8]:
        if not allowed():
            raise Incomplete
        scanned += 1
        sid = str(item.id)
        published_expiry = int(item.expire_date.timestamp())
        category=found[item.id][1]
        expiry=published_expiry if published_expiry>now else now+360
        boundary=[published_expiry,category,data.get("premium"),published_expiry>now]

        async def fetch(offset):
            if not allowed():
                raise Incomplete
            page = await client(functions.stories.GetStoryViewsListRequest(
                peer=peer, id=item.id, offset=offset, limit=100))
            if (not hasattr(page,"next_offset") or type(page.count)!=int or
                    (page.next_offset is not None and not isinstance(page.next_offset,str))):
                raise Incomplete
            if page.count > budget or any(not isinstance(v, types.StoryView) for v in page.views):
                raise Incomplete
            return page
        try:
            rows = await snapshot(fetch)
        except Incomplete:
            incomplete = True
            continue
        if time.time() >= expiry:
            continue
        budget -= len(rows)
        old = data.get("snapshots",{}).get(sid)
        if not old or old.get("boundary")!=boundary:
            old=None
        if old:old["expiry"]=expiry
        cache[sid], absent = compare(old, rows, now, expiry,max_age=max_age)
        cache[sid]["boundary"]=boundary
        # Отдельный срок жизни оповещения. Перед выдачей сервер повторно проверяет эпоху.
        for row in absent:
            notices.append((sid, row, min(expiry,now+360), now))
        if not budget:
            break
    if scanned < len(stories):
        incomplete = True
        for item in ordered[scanned:]:
            old = data.get("snapshots",{}).get(str(item.id))
            if old and old["expiry"] > now and now-old["at"] <= 360:
                cache[str(item.id)] = old
    if sum(len(s["seen"])+len(s["missing"]) for s in cache.values()) > MAX_ROWS*2:
        raise Incomplete
    same=cache.keys()==data.get("snapshots",{}).keys() and all(
        v["seen"]==data["snapshots"][k]["seen"] and not v["missing"] for k,v in cache.items())
    data["quiet"]=min(3,data.get("quiet",0)+1) if same and not incomplete and not notices else 0
    data.update(snapshots=cache, cursor=pos+scanned, pause=incomplete)
    if not incomplete:
        data["last"] = now
    return notices


def queue(account, vault, data, notices, message):
    owner = data["owner"]
    store = account.store
    if store.get("owner") != owner:
        raise ValueError("STORY_OWNER")
    current = vault.get(owner)
    if not current or current["epoch"] != data["epoch"]:
        return
    with store.db:
        if message:
            store.say(owner, message)
        for sid, row, expiry, now in notices:
            marker = ("story_seen_v2", owner, sid, row[0], row[3])
            if expiry <= time.time() or store.get(*marker):
                continue
            store.send("sendMessage", chat_id=owner, text=notice(sid, row, now),
                       protect_content=True, link_preview_options={"is_disabled":True},
                       _story_epoch=data["epoch"], _story_expiry=expiry)
            store.put(True, *marker, expires_at=expiry)


class Service:
    def __init__(self, runtime, vault, api_id, api_hash):
        self.runtime, self.vault = runtime, vault
        self.api_id, self.api_hash = api_id, api_hash
        self.tasks = {}
        self.heartbeat = 0
        self.errors = 0
        self.completed = 0
        from story_schedule import Pacer
        self.pacer=Pacer()

    def health(self):
        return dict(enabled=True, busy=len(self.tasks), errors=self.errors,
                    completed=self.completed, heartbeat=self.heartbeat,
                    running=time.time()-self.heartbeat < 15)

    def valid(self, data):
        current = self.vault.get(data["owner"])
        return current is not None and current["epoch"] == data["epoch"]

    def client(self, data):
        from telethon import TelegramClient
        from telethon.sessions import StringSession
        return TelegramClient(StringSession(data.get("session")), self.api_id, self.api_hash,
                              device_model="Journal Story Insights", receive_updates=data["mode"]=="qr",
                              catch_up=False, flood_sleep_threshold=0, request_retries=1,
                              connection_retries=1, timeout=8, auto_reconnect=False)

    async def authorize(self, client, data):
        import segno
        from telethon import errors
        owner = data["owner"]
        api = self.runtime.api
        message = None
        keep = False
        failure = "Срок входа истёк. Повторите /login."
        try:
            for _ in range(2):
                if not self.valid(data) or time.time() >= data["until"]:
                    return
                qr = await client.qr_login()
                png = io.BytesIO()
                segno.make(qr.url, micro=False).save(png, kind="png", scale=8)
                waiter = asyncio.create_task(qr.wait())
                try:
                    await asyncio.sleep(0)
                    if not self.valid(data):
                        return
                    sent = await api.call("sendPhoto", chat_id=owner, protect_content=True,
                        _upload=("photo","png",png.getvalue()), caption=(
                        "Вход в Journal на сервере даёт широкие права пользовательского сеанса. "
                        "Story Insights начнёт проверку автоматически. Если согласны, откройте "
                        "Telegram → Устройства → Подключить устройство. Сканируйте только свой QR."))
                    message = sent["message_id"]
                    while not waiter.done() and self.valid(data):
                        await asyncio.wait([waiter],timeout=1)
                    if not self.valid(data):
                        return
                    try:
                        user = await waiter
                    except asyncio.TimeoutError:
                        continue
                    if user.bot or user.id != owner or not self.valid(data):
                        failure = "Аккаунт не совпал. " + REVOKE
                        return
                    data.update(mode="watch", session=client.session.save(), snapshots={})
                    if not data["session"]:
                        raise ValueError("STORY_NO_SESSION")
                    if not self.vault.commit(data):
                        return
                    keep = True
                    await self.runtime.profile_work(owner, queue, self.vault, data, [],
                        "Вход подтверждён. Story Insights уже работает. Статус — /stories. Отзыв — /stories_off.")
                    return
                finally:
                    waiter.cancel()
                    await asyncio.gather(waiter,return_exceptions=True)
                    if message:
                        try:
                            await api.call("deleteMessage",chat_id=owner,message_id=message)
                        except Exception:
                            pass
                        message = None
        except errors.SessionPasswordNeededError:
            failure = "Telegram требует пароль 2FA. Этот способ входа недоступен. Не отправляйте пароль и не отключайте защиту."
        finally:
            if not keep:
                try:
                    async with asyncio.timeout(6):
                        if await client.is_user_authorized():
                            await client.log_out()
                finally:
                    if self.valid(data):
                        try:
                            await self.runtime.profile_work(owner, queue, self.vault, data, [], failure)
                        finally:
                            if self.valid(data):
                                self.vault.commit(data, delete=True)

    async def process(self, data):
        from telethon import errors
        owner = data["owner"]
        client = None
        delay = 120
        try:
            if data["mode"]=="qr" and not data.get("session") and time.time() >= data["until"]:
                if self.valid(data):
                    self.vault.commit(data, delete=True)
                return
            async with asyncio.timeout(90 if data["mode"]=="qr" else 45):
                client = self.client(data)
                await client.connect()
                if not self.valid(data):
                    return
                if data["mode"] == "qr":
                    if data.get("session"):
                        me = await client.get_me()
                        if me:
                            if me.id == owner and not me.bot:
                                data.update(mode="watch",snapshots={})
                                self.vault.commit(data)
                            else:
                                await client.log_out()
                                self.vault.commit(data, delete=True)
                            return
                    data["session"] = client.session.save()
                    if not self.vault.commit(data):
                        return
                    await self.authorize(client, data)
                    return
                if data["mode"] == "revoke":
                    if await client.get_me() and not await client.log_out():
                        raise OSError("STORY_LOGOUT")
                    await self.finish(data, "Доступ отозван. Серверный сеанс удалён.")
                    return
                await self.pacer.acquire()
                me = await client.get_me()
                if not me or me.id != owner or me.bot:
                    await self.finish(data, "Сеанс недействителен. " + REVOKE + " Вход — /login.")
                    return
                from story_schedule import interval
                data.update(premium=bool(getattr(me,"premium",False)),calls=1)
                async def request(req):
                    await self.pacer.acquire()
                    if not self.valid(data):raise Incomplete
                    data["calls"]+=1
                    return await client(req)
                notices = await inspect_stories(request, data, lambda:self.valid(data))
                with self.vault.lock:
                    n,q=self.vault.db.execute("SELECT COUNT(*),COUNT(CASE WHEN due<=? THEN 1 END) FROM profiles",(time.time(),)).fetchone()
                delay=interval(data,n,max(0,q-2),getattr(os,'getloadavg',lambda:(0,))()[0])
                if self.valid(data):
                    data["session"] = client.session.save()
                    await self.runtime.profile_work(owner,queue,self.vault,data,notices,None)
                    if self.valid(data):
                        data["planned"]=delay
                        data["failures"]=0
                        self.vault.commit(data,delay)
                        self.completed += 1
                    return
        except (errors.UnauthorizedError, errors.AuthKeyDuplicatedError):
            await self.finish(data, "Сеанс завершён. Для нового входа — /login.")
            return
        except (errors.FloodWaitError,errors.FloodPremiumWaitError) as exc:
            delay = max(delay, exc.seconds+2)
        except Exception:
            self.errors += 1
        finally:
            if client:
                try:
                    async with asyncio.timeout(5):
                        await client.disconnect()
                except Exception:
                    self.errors += 1
        if self.valid(data):
            data["failures"]=min(5,data.get("failures",0)+1)
            delay=max(delay,120*2**(data["failures"]-1))
            data.update(pause=True, snapshots={},planned=0)
            self.vault.commit(data, delay)

    async def finish(self, data, message):
        try:
            await self.runtime.profile_work(data["owner"],queue,self.vault,data,[],message)
        finally:
            if self.valid(data):
                self.vault.commit(data, delete=True)

    async def loop(self):
        while True:
            self.heartbeat = time.time()
            for k, task in list(self.tasks.items()):
                if task.done():
                    if not task.cancelled() and task.exception():
                        self.errors += 1
                    del self.tasks[k]
            if len(self.tasks) < 2:
                try:
                    for data in self.vault.due(self.tasks, 2-len(self.tasks)):
                        self.tasks[self.vault.index(data["owner"])] = asyncio.create_task(self.process(data))
                except Exception:
                    self.errors += 1
                    await asyncio.sleep(5)
            await asyncio.sleep(1)

    async def stop(self):
        for task in self.tasks.values():
            task.cancel()
        await asyncio.gather(*self.tasks.values(), return_exceptions=True)
        self.tasks.clear()
