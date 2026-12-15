"""Фоновый обработчик личных историй в процессе Journal."""
import asyncio
import base64
import hmac
import io
import json
import os
from pathlib import Path
import re
import secrets
import sys
import time
from datetime import datetime, timezone

from story_bridge import Vault
from tools.story_insights import Incomplete, clean

REVOKE = "Откройте Telegram → Настройки → Устройства. Завершите сеанс Journal Story Insights, если он ещё виден."
MAX_ROWS = 10000
AUTH_TTL = 600
AUTH_ATTEMPTS = 5
CHALLENGE_TTL = 180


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
    origin = config.get("auth_origin") or os.getenv("JOURNAL_STORY_AUTH_ORIGIN", "")
    listen = config.get("auth_listen") or os.getenv("JOURNAL_STORY_AUTH_LISTEN", "127.0.0.1:8787")
    cert = config.get("auth_cert") or os.getenv("JOURNAL_STORY_AUTH_CERT") or None
    cert_key = config.get("auth_key") or os.getenv("JOURNAL_STORY_AUTH_KEY") or None
    if origin:
        from story_auth import validate_origin, parse_listen
        origin = validate_origin(origin)
        parse_listen(listen)
        if bool(cert) != bool(cert_key):
            raise ValueError("STORY_AUTH_TLS")
    else:
        origin = None
    vault = Vault(root/"profiles.sqlite", key, runtime.bot_id)
    return Service(runtime, vault, config["api_id"], config["api_hash"],
                   auth_origin=origin, auth_listen=listen if origin else None,
                   auth_cert=cert, auth_key=cert_key)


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
    from story_schedule import catalog
    peer = types.InputPeerSelf()
    keys = [kind+"_"+field for kind in ("archive","profile") for field in ("cursor","total","done")]
    cursors = {k: data.get(k, 0) for k in keys}
    found = await catalog(client, data, allowed, time.time())
    now = int(time.time())
    previous = data.get("snapshots", {})
    cache = {k: v for k, v in previous.items()
             if v["expiry"] > now and 0 <= now-v["at"] <= 360}
    notices = []
    remaining = set(data.get("resume", []))
    visited = set(data.get("visited", []))
    # При длинном архиве активные истории получают отдельный срок повторного чтения.
    refresh = {i for i,(_,kind) in found.items() if kind=="active" and
               i in visited and now-cache.get(str(i),{}).get("at",now)>=30}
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
    same = kept.keys() == previous.keys() and all(
        v["seen"] == previous[k]["seen"] and not v["missing"] for k,v in kept.items())
    data["quiet"] = min(3, data.get("quiet",0)+1) if same and not failed and not notices else 0
    data.update(issues=issues,unavailable=unavailable,snapshots=kept, pending=pending, pause=bool(failed), partial=failed, pages=pages)
    if not pending and not data["cycle_partial"]:
        data["last"] = now
    return [n for n in notices if n[0] in kept]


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
    def __init__(self, runtime, vault, api_id, api_hash, *, auth_origin=None,
                 auth_listen=None, auth_cert=None, auth_key=None):
        self.runtime, self.vault = runtime, vault
        self.api_id, self.api_hash = api_id, api_hash
        self.auth_origin, self.auth_listen = auth_origin, auth_listen
        self.auth_cert, self.auth_key = auth_cert, auth_key
        self.auth_server = None
        self.auth_failed = False
        self.auth_lock = asyncio.Lock()
        self.challenges = {}
        self.tasks = {}
        self.heartbeat = 0
        self.errors = 0
        self.completed = 0
        from story_schedule import Pacer
        self.pacer=Pacer()
        self.running_profiles=set()

    def health(self):
        return dict(enabled=True, busy=len(self.tasks), errors=self.errors,
                    completed=self.completed, heartbeat=self.heartbeat,
                    running=time.time()-self.heartbeat < 15,
                    auth_server=bool(self.auth_server), auth_configured=bool(self.auth_origin))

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
                        "Telegram → Устройства → Подключить устройство. Сканируйте только свой QR. "
                        "При двухэтапной проверке пароль вводится только на защищённой странице Journal."))
                    message = sent["message_id"]
                    while not waiter.done() and self.valid(data):
                        await asyncio.wait([waiter],timeout=1)
                    if not self.valid(data):
                        return
                    try:
                        user = await waiter
                    except asyncio.TimeoutError:
                        continue
                    except errors.SessionPasswordNeededError:
                        session = client.session.save()
                        if not session or not self.valid(data) or time.time() >= data["until"]:
                            return
                        token = secrets.token_urlsafe(32)
                        pending = dict(data)
                        pending.update(mode="2fa", session=session, until=time.time() + AUTH_TTL,
                                       token_hash=self.vault.token_hash(token), attempts=0,
                                       auth_msg=None)
                        pending.pop("last", None)
                        pending.pop("pending", None)
                        pending.pop("planned", None)
                        pending.pop("pause", None)
                        if not self.vault.commit(pending, delay=AUTH_TTL):
                            return
                        keep = True
                        try:
                            await self._send_auth_link(pending, token)
                        except Exception:
                            await self._cancel_pending(
                                pending, "Не удалось отправить защищённую ссылку подтверждения. Повторите /login позже.",
                                client=client)
                        return
                    if user.bot or user.id != owner or not self.valid(data):
                        failure = "Аккаунт не совпал. " + REVOKE
                        return
                    data.update(mode="watch", session=client.session.save(), snapshots={})
                    data.pop("until", None)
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
        except errors.SessionPasswordNeededError:
            failure = "Не удалось перейти к подтверждению 2FA. Повторите /login. Не отправляйте пароль в чат и не отключайте защиту."
        finally:
            if message:
                try:
                    await api.call("deleteMessage", chat_id=owner, message_id=message)
                except Exception:
                    pass
            if not keep:
                try:
                    async with asyncio.timeout(6):
                        if await client.is_user_authorized():
                            await client.log_out()
                except Exception:
                    pass
                finally:
                    if self.valid(data):
                        try:
                            await self.runtime.profile_work(owner, queue, self.vault, data, [], failure)
                        finally:
                            if self.valid(data):
                                self.vault.commit(data, delete=True)

    async def start_auth(self):
        if not self.auth_origin or self.auth_server is not None:
            return
        try:
            from story_auth import AuthServer
            server = AuthServer(self, self.auth_listen, self.auth_origin,
                                self.auth_cert, self.auth_key)
            await server.start()
            self.auth_server = server
            self.auth_failed = False
        except Exception:
            self.auth_server = None
            self.auth_failed = True

    async def close_auth(self):
        if self.auth_server is not None:
            try:
                await self.auth_server.close()
            except Exception:
                pass
            self.auth_server = None

    async def _send_auth_link(self, data, token):
        await self.start_auth()
        if not self.auth_origin or self.auth_server is None:
            raise ValueError("STORY_AUTH_UNAVAILABLE")
        url = self.auth_origin + "/story-auth/#" + token
        text = ("<b>Story Insights · подтверждение 2FA</b>\n"
                "Аккаунт защищён двухэтапной проверкой. Откройте защищённую страницу Journal и введите пароль Telegram только там. "
                "Пароль обрабатывается в вашем браузере и не передаётся в чат.\n"
                "Ссылка одноразовая и действует 10 минут. Если вы не начинали вход, отмените его командой /stories_off.")
        sent = await self.runtime.api.call(
            "sendMessage", chat_id=data["owner"], text=text, parse_mode="HTML",
            protect_content=True, link_preview_options={"is_disabled": True},
            reply_markup={"inline_keyboard": [[{"text": "Открыть защищённое окно", "url": url}]]})
        message_id = sent["message_id"] if isinstance(sent, dict) else sent
        data["auth_msg"] = int(message_id)
        if not self.vault.commit(data, delay=max(1, int(data["until"] - time.time()))):
            try:
                await self.runtime.api.call("deleteMessage", chat_id=data["owner"], message_id=int(message_id))
            except Exception:
                pass
            raise ValueError("STORY_AUTH_CANCELLED")

    @staticmethod
    async def _disconnect(client):
        if client is None:
            return
        try:
            async with asyncio.timeout(5):
                await client.disconnect()
        except Exception:
            pass

    async def _safe_logout(self, client):
        try:
            async with asyncio.timeout(8):
                if client is None:
                    return
                import inspect
                connected = client.is_connected()
                if inspect.isawaitable(connected):
                    connected = await connected
                if connected:
                    await client.log_out()
        except Exception:
            pass

    async def _delete_auth_message(self, data):
        mid = data.pop("auth_msg", None)
        owner = data.get("owner")
        if not mid or owner is None:
            return
        try:
            await self.runtime.api.call("deleteMessage", chat_id=owner, message_id=int(mid))
        except Exception:
            pass

    async def _finish_pending(self, data, message):
        owner = data["owner"]
        try:
            await self.runtime.profile_work(owner, queue, self.vault, data, [], message)
        except Exception:
            pass
        await self._delete_auth_message(data)
        if self.valid(data):
            self.vault.commit(data, delete=True)

    async def _cancel_pending(self, data, message, *, client=None):
        if client is not None:
            await self._safe_logout(client)
        await self._finish_pending(data, message)

    async def _discard_pending_session(self, data):
        if not data.get("session"):
            return
        client = None
        try:
            async with asyncio.timeout(12):
                client = self.client(data)
                await client.connect()
                await self._safe_logout(client)
        except Exception:
            pass
        finally:
            await self._disconnect(client)

    async def issue_challenge(self, token):
        async with self.auth_lock:
            return await self._issue_challenge(token)

    async def _issue_challenge(self, token):
        from story_auth import AuthError
        from telethon import functions, types
        from telethon import password as pwd_mod
        try:
            token_hash = self.vault.token_hash(token)
        except ValueError:
            raise AuthError("expired", 410) from None
        data = self.vault.find_token(token_hash)
        now = time.time()
        if not data or data.get("mode") != "2fa" or data.get("until", 0) <= now:
            raise AuthError("expired", 410)
        if int(data.get("attempts", 0)) >= AUTH_ATTEMPTS:
            raise AuthError("too_many_attempts", 429, data={"attempts_left": 0})
        self.challenges = {k: v for k, v in self.challenges.items()
                           if v.get("until", 0) > now and not v.get("used")}
        owned = [k for k, v in self.challenges.items() if v.get("owner") == data["owner"]]
        if len(owned) >= 8:
            for key in owned[:4]:
                self.challenges.pop(key, None)
        client = None
        try:
            async with asyncio.timeout(20):
                client = self.client(data)
                await client.connect()
                pwd = await client(functions.account.GetPasswordRequest())
        except Exception:
            raise AuthError("unavailable", 503) from None
        finally:
            await self._disconnect(client)
        algo = getattr(pwd, "current_algo", None)
        if (not isinstance(pwd, types.account.Password) or getattr(pwd, "has_password", False) is not True
                or not isinstance(algo, types.PasswordKdfAlgoSHA256SHA256PBKDF2HMACSHA512iter100000SHA256ModPow)):
            raise AuthError("unavailable", 503)
        try:
            pwd_mod.check_prime_and_good(algo.p, algo.g)
            if not pwd_mod.is_good_large(int.from_bytes(pwd.srp_B, "big"), int.from_bytes(algo.p, "big")):
                raise ValueError()
            if (not isinstance(pwd.srp_id, int) or not algo.salt1 or not algo.salt2
                    or len(algo.p) != 256 or len(pwd.srp_B) != 256
                    or len(algo.salt1) > 128 or len(algo.salt2) > 128):
                raise ValueError()
        except Exception:
            raise AuthError("unavailable", 503) from None
        challenge = secrets.token_urlsafe(24)
        self.challenges[challenge] = {
            "owner": data["owner"], "token_hash": token_hash, "epoch": data["epoch"],
            "srp_id": pwd.srp_id, "until": time.time() + CHALLENGE_TTL, "used": False,
        }
        return {
            "ok": True, "challenge": challenge, "hint": pwd.hint or "",
            "srp": {
                "srp_id": str(pwd.srp_id), "g": algo.g, "p": algo.p.hex(),
                "salt1": algo.salt1.hex(), "salt2": algo.salt2.hex(), "B": pwd.srp_B.hex(),
            },
        }

    async def verify_challenge(self, token, challenge_id, srp_id, a_hex, m1_hex):
        async with self.auth_lock:
            return await self._verify_challenge(token, challenge_id, srp_id, a_hex, m1_hex)

    async def _verify_challenge(self, token, challenge_id, srp_id, a_hex, m1_hex):
        from story_auth import AuthError
        from telethon import errors, functions, types
        if (not isinstance(challenge_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{32}", challenge_id)
                or not isinstance(srp_id, str) or not re.fullmatch(r"-?[0-9]{1,20}", srp_id)
                or not isinstance(a_hex, str) or not re.fullmatch(r"[0-9a-f]{512}", a_hex)
                or not isinstance(m1_hex, str) or not re.fullmatch(r"[0-9a-f]{64}", m1_hex)):
            raise AuthError("challenge_expired", 410)
        challenge = self.challenges.pop(challenge_id, None)
        now = time.time()
        if not challenge or challenge.get("until", 0) < now or challenge.get("used"):
            raise AuthError("challenge_expired", 410)
        try:
            token_hash = self.vault.token_hash(token)
        except ValueError:
            raise AuthError("expired", 410) from None
        if not hmac.compare_digest(token_hash, challenge["token_hash"]):
            raise AuthError("expired", 410)
        data = self.vault.find_token(token_hash)
        if (not data or data.get("mode") != "2fa" or data.get("until", 0) <= now
                or data.get("epoch") != challenge["epoch"]):
            raise AuthError("expired", 410)
        if int(data.get("attempts", 0)) >= AUTH_ATTEMPTS:
            raise AuthError("too_many_attempts", 429, data={"attempts_left": 0})
        srp_id_int = int(srp_id)
        if srp_id_int != challenge["srp_id"]:
            raise AuthError("challenge_expired", 410)
        try:
            a_bytes, m1_bytes = bytes.fromhex(a_hex), bytes.fromhex(m1_hex)
            if int.from_bytes(a_bytes, "big") <= 0:
                raise ValueError()
        except ValueError:
            raise AuthError("challenge_expired", 410) from None
        client = None
        try:
            async with asyncio.timeout(25):
                client = self.client(data)
                await client.connect()
                result = await client(functions.auth.CheckPasswordRequest(
                    types.InputCheckPasswordSRP(srp_id_int, a_bytes, m1_bytes)))
        except errors.PasswordHashInvalidError:
            await self._disconnect(client)
            client = None
            data["attempts"] = int(data.get("attempts", 0)) + 1
            left = max(0, AUTH_ATTEMPTS - data["attempts"])
            if left <= 0:
                await self._discard_pending_session(data)
                await self._finish_pending(data, "Попытки подтверждения 2FA исчерпаны. Запрос закрыт. Повторите /login.")
                raise AuthError("too_many_attempts", 429, data={"attempts_left": 0}) from None
            if not self.vault.commit(data, delay=max(1, int(data["until"] - time.time()))):
                raise AuthError("expired", 410) from None
            raise AuthError("invalid_password", 400, data={"attempts_left": left}) from None
        except (errors.SrpIdInvalidError, errors.SrpPasswordChangedError):
            await self._disconnect(client)
            client = None
            raise AuthError("challenge_expired", 410) from None
        except errors.FloodWaitError as exc:
            await self._disconnect(client)
            client = None
            raise AuthError("rate_limited", 429,
                            data={"retry_after": max(1, min(int(getattr(exc, "seconds", 5)), 600))}) from None
        except Exception:
            await self._disconnect(client)
            client = None
            raise AuthError("unavailable", 503) from None
        try:
            user = getattr(result, "user", None)
            if not isinstance(user, types.User) or user.bot or user.id != data["owner"]:
                await self._safe_logout(client)
                await self._finish_pending(data, "Аккаунт не совпал. " + REVOKE)
                raise AuthError("wrong_account", 409)
            session = client.session.save()
            if not session:
                raise ValueError()
            updated = dict(data)
            updated.update(mode="watch", session=session, snapshots={})
            for field in ("token_hash", "attempts", "until", "auth_msg"):
                updated.pop(field, None)
            committed = self.vault.commit_new_epoch(updated)
            if committed is None:
                await self._safe_logout(client)
                raise AuthError("cancelled", 410)
            await self._delete_auth_message(data)
            try:
                await self.runtime.profile_work(data["owner"], queue, self.vault, committed, [],
                    "Вход подтверждён. Story Insights уже работает. Статус — /stories. Отзыв — /stories_off.")
            except Exception:
                pass
            return {"ok": True}
        finally:
            await self._disconnect(client)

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
            if data["mode"]=="2fa":
                if time.time() < data.get("until", 0):
                    if self.valid(data):
                        self.vault.commit(data, delay=max(1, int(data["until"] - time.time())))
                    return
                await self._discard_pending_session(data)
                await self._finish_pending(data, "Срок подтверждения входа истёк. Повторите /login.")
                return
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
                    await self._delete_auth_message(data)
                    try:
                        logged = await client.log_out()
                    except Exception:
                        logged = False
                    if logged is True:
                        await self.finish(data, "Доступ отозван. Серверный сеанс удалён.")
                    else:
                        await self.finish(data, "Сеанс не удалось завершить автоматически. " + REVOKE)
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
            await self.finish(data, "Сеанс завершён. Для нового входа — /login.")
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
            data.update(pause=True, snapshots={},planned=0)
            self.vault.commit(data, delay)

    async def finish(self, data, message):
        try:
            await self.runtime.profile_work(data["owner"],queue,self.vault,data,[],message)
        finally:
            if self.valid(data):
                self.vault.commit(data, delete=True)

    async def loop(self):
        await self.start_auth()
        try:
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
        finally:
            await self.close_auth()

    async def stop(self):
        for task in self.tasks.values():
            task.cancel()
        await asyncio.gather(*self.tasks.values(), return_exceptions=True)
        self.tasks.clear()
        await self.close_auth()
