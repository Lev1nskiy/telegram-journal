"""Фоновый обработчик личных историй в процессе Journal."""
import asyncio
import base64
from html import escape
import io
import json
import os
from pathlib import Path
import re
import secrets
import sys
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from story_bridge import (
    LEGACY_CONSENT_NOTICE,
    TWO_FA_NOTICE,
    Vault,
)
from story_legal import POLICY_SHA256, POLICY_VERSION, CONSENT_SHA256, CONSENT_VERSION
from tools.story_insights import Incomplete, clean

REVOKE = "Проверьте «Устройства» в Telegram."
MAX_ROWS = 10000


def _zone_for(store, owner):
    zone = "Europe/Moscow"
    try:
        memory = getattr(store, "memory", None)
        if memory is not None and hasattr(memory, "zone"):
            zone = memory.zone(owner) or zone
        elif hasattr(store, "get"):
            zone = store.get("memory_timezone", owner) or zone
    except Exception:
        zone = "Europe/Moscow"
    try:
        return ZoneInfo(zone)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("Europe/Moscow")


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


def notice(story, row, now, zone="Europe/Moscow"):
    uid, name, username, viewed = row
    if isinstance(zone, ZoneInfo):
        tz = zone
    else:
        try:
            tz = ZoneInfo(zone)
        except (ZoneInfoNotFoundError, ValueError, TypeError):
            tz = ZoneInfo("Europe/Moscow")
    safe = re.sub(r"[^\w \-]", "", str(name)).strip() or "Имя недоступно"
    detected = datetime.fromtimestamp(now, tz)
    viewed_local = datetime.fromtimestamp(int(viewed), tz) if viewed else None
    compact = bool(viewed_local and viewed_local.date() == detected.date())
    detected_text = detected.strftime("%H:%M" if compact else "%d.%m.%Y, %H:%M")
    if viewed_local is None:
        viewed_text = "время недоступно"
    elif compact:
        viewed_text = viewed_local.strftime("%H:%M")
    else:
        viewed_text = viewed_local.strftime("%d.%m.%Y, %H:%M")
    valid_username = isinstance(username, str) and re.fullmatch(r"[a-zA-Z0-9_]{1,32}", username)
    if valid_username:
        identity = f'<a href="https://t.me/{username}">@{escape(username)}</a> · ID {uid}'
    else:
        identity = f"ID {uid}"
    return (f"История №{story} · Просмотр исчез\n\n{escape(safe)}\n{identity}\n\n"
            f"Просмотр: {viewed_text}\n"
            f"Обнаружено: {detected_text}")


def compare(old, rows, now, expiry, *, max_age=360):
    previous = old if old and 0 <= now-old["at"] <= max_age and old["expiry"] == expiry else {}
    current = [[v.user_id, clean(v.name), v.username, int(v.viewed.timestamp()) if v.viewed else 0]
               for v in rows.values()]
    missing = [v for v in previous.get("seen", []) if v[0] not in rows]
    absent = [v for v in previous.get("missing", []) if v[0] not in rows]
    return dict(seen=current, missing=missing, at=now, expiry=expiry), absent


async def read_views(fetch, valid, metadata=None):
    """Проверяем количество всех элементов. Сравниваем только обычные просмотры."""
    from telethon import types, utils
    from tools.story_insights import Viewer
    offset = ""
    offsets, public, rows = set(), set(), {}
    unavailable = set()
    count = None
    while valid() and offset not in offsets and len(offsets) < 100:
        offsets.add(offset)
        page = await fetch(offset)
        if count is None:
            count = page.count
        if type(page.count) is not int or count != page.count or not 0 <= count <= MAX_ROWS:
            raise Incomplete("count_changed_or_large")
        users = {u.id: u for u in page.users}
        for entry in page.views:
            if isinstance(entry, types.StoryView):
                uid = entry.user_id
                user = users.get(uid)
                if type(uid) is not int or uid <= 0 or uid in rows or uid in unavailable:
                    raise Incomplete("duplicate_or_invalid")
                if not isinstance(user, types.User) or user.deleted:
                    # Есть элемент ответа, но нет действующей карточки. Не сохранять личность.
                    unavailable.add(uid)
                    continue
                name = " ".join(filter(None, (user.first_name, user.last_name)))
                rows[uid] = Viewer(uid, clean(name), user.username or "", entry.date)
                continue
            if isinstance(entry, types.StoryViewPublicForward):
                item = ("forward", utils.get_peer_id(entry.message.peer_id), entry.message.id)
            elif isinstance(entry, types.StoryViewPublicRepost):
                item = ("repost", utils.get_peer_id(entry.peer_id), entry.story.id)
            else:
                raise Incomplete("unknown_entry")
            if item in public or not item[1] or not item[2]:
                raise Incomplete("public_duplicate")
            public.add(item)
        offset = page.next_offset
        if offset is not None and not isinstance(offset, str):
            raise Incomplete("bad_offset")
        if not offset:
            if len(rows) + len(public) + len(unavailable) != count or not valid():
                raise Incomplete("count_mismatch")
            if metadata is not None:
                metadata["unavailable"] = len(unavailable)
            return rows
        if not page.views or len(rows) + len(public) + len(unavailable) > count:
            raise Incomplete("empty_or_overrun")
    raise Incomplete("offset_cycle_or_limit")


async def inspect_stories(client, data, allowed):
    from telethon import functions, types
    from story_schedule import ARCHIVE_PAUSE, catalog
    peer = types.InputPeerSelf()
    keys = [kind+"_"+field for kind in ("archive","profile") for field in ("cursor","total","done")]
    now = int(time.time())
    full = bool(data.get("pending") or not data.get("last") or now - data.get("last", 0) >= ARCHIVE_PAUSE)
    cursors = {k: data.get(k, 0) for k in keys} if full else {}
    found = await catalog(client, data, allowed, time.time(), full=full)
    now = int(time.time())
    previous = data.get("snapshots", {})
    cache = {k: v for k, v in previous.items()
             if v["expiry"] > now and 0 <= now-v["at"] <= 360}
    if not full:
        active_ids = {str(i) for i,(_,kind) in found.items() if kind=="active"}
        cache = {k: v for k, v in cache.items()
                 if ((v.get("boundary") or [None, None])[1] != "active" or k in active_ids)}
    notices = []
    remaining = set(data.get("resume", []))
    visited = set(data.get("visited", [])) if full else set()
    # При длинном архиве активные истории получают отдельный срок повторного чтения.
    refresh = {i for i,(_,kind) in found.items() if kind=="active" and i in visited} if full else set()
    ordered = sorted(found.keys()-visited, key=lambda i: (i not in remaining, found[i][1] != "active", -i))
    # Продвижение старой очереди обязательно даже при постоянном потоке новых публикаций.
    if ordered:
        ordered[1:1]=sorted(refresh)
    else:
        ordered=sorted(refresh)
    pages = 0
    failed = 0
    issues = {}
    unavailable = 0
    data["resume"] = []
    deferred=False
    deadline = time.monotonic() + 30
    # Бюджет времени, а не количества историй. Между проходами храним прогресс.
    for pos, index in enumerate(ordered):
        if not allowed():
            raise Incomplete
        if pos and time.monotonic() >= deadline-3 and index not in refresh:
            data["resume"] = ordered[pos:]
            data.update(cursors)
            break
        if index in refresh and time.monotonic() >= deadline-3:
            continue
        deferred=False
        visited.add(index)
        item, category = found[index]
        sid = str(index)
        old = cache.pop(sid, None)
        published = int(item.expire_date.timestamp())
        active = published > now
        boundary = [published, category, data.get("premium"), active]
        if not old or old.get("boundary") != boundary or data.get("pause"):
            old = None

        async def fetch(offset):
            nonlocal pages
            nonlocal deferred
            if time.monotonic() >= deadline:
                deferred=True
                raise Incomplete
            if not allowed():
                raise Incomplete
            pages += 1
            return await client(functions.stories.GetStoryViewsListRequest(
                peer=peer, id=index, offset=offset, limit=100))
        try:
            meta = {}
            rows = await read_views(fetch, allowed, meta)
            if meta["unavailable"]:
                unavailable += meta["unavailable"]
                # Нельзя делать выводы об исчезновении при неполных карточках.
                old = None
            # Если исчезла запись, исключаем сдвиг страниц при изменении списка.
            if old and any(v[0] not in rows for v in old["seen"] + old["missing"]):
                again = {}
                if rows != await read_views(fetch, allowed, again) or again["unavailable"]:
                    raise Incomplete("unstable")
        except Incomplete as exc:
            if deferred and pos and index not in refresh:
                visited.discard(index)
                data["resume"] = [i for i in ordered[pos:] if i not in visited]
                data.update(cursors)
                break
            reason = str(exc) if exc.args else "deadline_or_cancel"
            issues[reason] = issues.get(reason,0)+1
            failed += 1
            continue
        stamp = int(time.time())
        if active and stamp >= published:
            failed += 1
            continue
        expiry = published if active else stamp + 360
        if old:
            old = dict(old, expiry=expiry)
        current, absent = compare(old, rows, stamp, expiry)
        current["boundary"] = boundary
        cache[sid] = current
        for row in absent:
            notices.append((sid, row, min(expiry, stamp+360), stamp))
    # Не сохраняем вырезанные фрагменты снимка при нехватке места.
    used = 0
    kept = {}
    for sid, state in sorted(cache.items(), key=lambda pair: -pair[1]["at"]):
        size = len(json.dumps(state, ensure_ascii=False).encode()) + 32
        if used+size <= 880000:
            kept[sid] = state
            used += size
        else:
            failed += 1
    pending = bool(data["resume"] or data.get("more_catalog"))
    if full or pending:
        data["visited"] = sorted(visited) if pending else []
        data["cycle_failed"] = data.get("cycle_failed",0)+failed
        data["processed"] = len(visited)
        if not pending:
            # После конца каталога удаляем устаревшие данные недоступных историй.
            kept={sid:v for sid,v in kept.items() if int(sid) in visited}
            for key in keys:
                data.pop(key,None)
            data["cycle_size"] = len(visited)
            data["cycle_partial"] = data.pop("cycle_failed")
    else:
        data["visited"] = []
    same = kept.keys() == previous.keys() and all(
        v["seen"] == previous[k]["seen"] and not v["missing"] for k,v in kept.items())
    data["quiet"] = min(3, data.get("quiet",0)+1) if same and not failed and not notices else 0
    data.update(issues=issues,unavailable=unavailable,snapshots=kept, pending=pending, pause=bool(failed), partial=failed, pages=pages)
    if full and not pending and not data.get("cycle_partial"):
        data["last"] = now
    return [n for n in notices if n[0] in kept]


def consent_notice(account, vault, data):
    owner = data["owner"]
    store = account.store
    if store.get("owner") != owner:
        raise ValueError("STORY_OWNER")
    current = vault.get(owner)
    if not current or current["epoch"] != data["epoch"]:
        return
    if vault.has_valid_consent(owner):
        return
    marker = f"{POLICY_VERSION}:{POLICY_SHA256}:{CONSENT_VERSION}:{CONSENT_SHA256}"
    if data.get("legal_notice") == marker:
        return
    token = data.get("offer")
    if not (isinstance(token, str) and re.fullmatch(r"[0-9a-f]{12}", token)):
        token = secrets.token_hex(6)
        data["offer"] = token
    data["legal_notice"] = marker
    keyboard = {"inline_keyboard": [
        [{"text": "Документы", "callback_data": f"sl:{token}:docs"}],
        [{"text": "Даю согласие", "callback_data": f"sl:{token}:connect"}],
        [{"text": "Отключить Story Insights", "callback_data": f"sl:{token}:revoke"}],
    ]}
    store.send("sendMessage", chat_id=owner, text=LEGACY_CONSENT_NOTICE,
               link_preview_options={"is_disabled": True},
               reply_markup=keyboard, _journal_icon="statistics")


def queue(account, vault, data, notices, message):
    owner = data["owner"]
    store = account.store
    if store.get("owner") != owner:
        raise ValueError("STORY_OWNER")
    current = vault.get(owner)
    if not current or current["epoch"] != data["epoch"]:
        return
    zone = _zone_for(store, owner)
    consent_valid = vault.has_valid_consent(owner)
    with store.db:
        if message:
            store.say(owner, message)
        if consent_valid:
            for sid, row, expiry, now in notices:
                marker = ("story_seen_v2", owner, sid, row[0], row[3])
                if expiry <= time.time() or store.get(*marker):
                    continue
                store.send("sendMessage", chat_id=owner, text=notice(sid, row, now, zone),
                           parse_mode="HTML", protect_content=True,
                           link_preview_options={"is_disabled": True},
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
        self.running_profiles=set()
        icons = getattr(runtime, "icons", None)
        if icons is None:
            from journal_icons import IconDispatch
            icons = IconDispatch.configured()
        self.icons = icons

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
                              device_model="Journal Story Insights", receive_updates=data["mode"] in ("qr","watch"),
                              catch_up=False, flood_sleep_threshold=0, request_retries=1,
                              connection_retries=1, timeout=8, auto_reconnect=False)

    async def authorize(self, client, data):
        import segno
        from telethon import errors
        owner = data["owner"]
        api = self.runtime.api
        message = None
        keep = False
        failure = "QR-код устарел. Повторите /login."
        offer = data.get("offer", "")
        cancel_rows = ([[{"text": "← Отмена", "callback_data": f"sl:{offer}:cancel"}]]
                       if isinstance(offer, str) and re.fullmatch(r"[0-9a-f]{12}", offer) else None)
        try:
            for _ in range(2):
                if not self.valid(data) or time.time() >= data["until"]:
                    return
                qr = await client.qr_login()
                png = io.BytesIO()
                segno.make(qr.url, micro=False).save(png, kind="png", scale=8)
                photo = png.getvalue()
                waiter = asyncio.create_task(qr.wait())
                try:
                    await asyncio.sleep(0)
                    if not self.valid(data):
                        return
                    caption = (
                        "Отсканируйте QR-код в Telegram.\n\n"
                        "Настройки → Устройства → Подключить устройство.\n\n"
                        "Вход создаёт сеанс Telegram с широкими правами для Story Insights. "
                        "Не пересылайте QR и не сканируйте чужой код.")
                    params = {"chat_id": owner, "protect_content": True, "caption": caption}
                    if cancel_rows:
                        params["reply_markup"] = {"inline_keyboard": cancel_rows}
                    rich = params
                    try:
                        if (getattr(self.icons, "available", False)
                                and getattr(self.icons, "mode", "STANDARD") != "STANDARD"
                                and getattr(self.icons, "disabled_until", 0) <= self.icons.now()):
                            rich = self.icons.compose(params)
                    except Exception:
                        rich = params
                    try:
                        sent = await api.call("sendPhoto", _upload=("photo", "png", photo), **rich)
                    except Exception as exc:
                        if (rich is not params and getattr(exc, "code", None) == 400
                                and getattr(exc, "category", None) == "custom_emoji_rejected"):
                            if hasattr(self.icons, "disabled_until"):
                                self.icons.disabled_until = self.icons.now() + 6 * 3600
                            sent = await api.call("sendPhoto", _upload=("photo", "png", photo), **params)
                        else:
                            failure = "Не удалось сформировать QR-код. Повторите /login."
                            raise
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
                        "Story Insights подключён.")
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
            try:
                await client.log_out()
            except Exception:
                pass
            failure = TWO_FA_NOTICE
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
        key=self.vault.index(data["owner"])
        if key in self.running_profiles or not self.valid(data):
            return
        self.running_profiles.add(key)
        try:
            await self._process(data)
        finally:
            self.running_profiles.discard(key)

    async def _process(self, data):
        from telethon import errors
        owner = data["owner"]
        client = None
        wait = 0
        try:
            if data["mode"]=="personal":
                if data["until"]<=time.time():
                    self.vault.commit(data,delete=True)
                return
            if data["mode"]=="qr" and not data.get("session") and time.time() >= data["until"]:
                if self.valid(data):
                    await self.finish(data, "QR-код устарел. Повторите /login.")
                return
            if data["mode"] == "watch" and not self.vault.has_valid_consent(owner):
                await self.runtime.profile_work(owner, consent_notice, self.vault, data)
                if self.valid(data):
                    self.vault.commit(data, 3600)
                return
            if data["mode"] == "qr" and not self.vault.has_valid_consent(owner):
                if self.valid(data):
                    await self.finish(data, "Подключение устарело. Откройте /login заново.")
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
                    session_ended = False
                    if await client.get_me():
                        if not await client.log_out():
                            raise OSError("STORY_LOGOUT")
                        session_ended = True
                    await self.finish(data, "Story Insights отключён.\nСессия Telegram завершена."
                                      if session_ended else "Story Insights отключён.")
                    return
                from telethon import events, types
                data["event"]=False
                async def changed(update):
                    if isinstance(update,types.UpdateNewStoryReaction) and str(update.story_id) in data.get("snapshots",{}):
                        data["event"]=True
                    if (isinstance(update,types.UpdateStory) and
                        isinstance(update.peer,types.PeerUser) and update.peer.user_id==owner):
                        data["event"]=True
                if hasattr(client,"add_event_handler") and not asyncio.iscoroutinefunction(client.add_event_handler):
                    client.add_event_handler(changed,events.Raw((types.UpdateStory,types.UpdateNewStoryReaction)))
                began=time.monotonic()
                await self.pacer.acquire()
                me = await client.get_me()
                if not me or me.id != owner or me.bot:
                    try:
                        self.vault.revoke_consent(owner)
                    except Exception:
                        pass
                    await self.finish(data, "Сеанс недействителен. Story Insights отключён. " + REVOKE + " Вход — /login.")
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
                data["spent"]=time.monotonic()-began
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
            try:
                self.vault.revoke_consent(owner)
            except Exception:
                pass
            await self.finish(data, "Сеанс Telegram завершён. Story Insights отключён. Для нового входа — /login.")
            return
        except (errors.FloodWaitError,errors.FloodPremiumWaitError) as exc:
            wait = exc.seconds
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
            data["failures"]=min(7,data.get("failures",0)+1)
            from story_schedule import retry
            delay=retry(data["failures"],wait)
            # Не пропускаем целую страницу после обрыва RPC.
            for field in ("profile_cursor","archive_cursor","profile_total","archive_total",
                          "profile_done","archive_done","resume","visited","cycle_failed"):
                data.pop(field,None)
            data.update(pause=True, snapshots={},planned=delay)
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
