"""Личный журнал входящих сообщений Telegram. Запуск: python bot.py"""
import base64
import fcntl
import getpass
import hashlib
import hmac
import json
import os
import re
import sqlite3
import sys
import time
from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request

from cryptography.fernet import Fernet

from archive_media import fetch_file, hardened_opener, multipart
from archive_search import ArchiveSearch
from dialog_archive import DialogArchive, is_ephemeral
from event_inspector import EventInspector as Diagnostics
from journal_accounts import Account, Accounts
from journal_memory import JournalMemory
from reply_media_probe import ReplyMediaProbe

UPDATES = ["message", "business_connection", "business_message",
           "edited_business_message", "deleted_business_messages"]
CACHE_SECONDS = 30 * 86400
MAX_SEND_ATTEMPTS = 5
VERSION = "2.5.8.1 RC"
DELIVERY_SLICE_SECONDS = 2.0
MOSCOW = timezone(timedelta(hours=3))
MESSAGE_CHARS = 1950  # Conservative limit for Telegram's UTF-16 length.
MEDIA = {
    "animation": ("sendAnimation", "Анимация"), "photo": ("sendPhoto", "Фото"),
    "video": ("sendVideo", "Видео"), "voice": ("sendVoice", "Голосовое"),
    "video_note": ("sendVideoNote", "Видеосообщение"), "audio": ("sendAudio", "Аудио"),
    "sticker": ("sendSticker", "Стикер"), "document": ("sendDocument", "Файл"),
}


class ApiError(Exception):
    def __init__(self, code, retry=5, category="api"):
        self.code, self.retry = code, retry
        self.category = category
        super().__init__(f"Telegram API: {code}")


def _safe_urlopen(req, timeout=45):
    import urllib.request
    current = urllib.request.urlopen
    # Test fixtures (and explicit in-process transports) replace the stdlib
    # opener; production always uses the hardened, proxy-free, redirect-free
    # opener below.
    if getattr(current, "__module__", "") != "urllib.request":
        return current(req, timeout=timeout)
    return hardened_opener().open(req, timeout=timeout)


# Kept as a module attribute for existing monkeypatch-based tests; the default
# implementation is hardened (no redirects, no ambient proxy environment).
urlopen = _safe_urlopen


def telegram(token):
    def call(method, _upload=None, **params):
        data, content_type = (multipart(params, _upload) if _upload else
                              (json.dumps(params).encode(), "application/json"))
        req = Request(f"https://api.telegram.org/bot{token}/{method}",
                      data=data, headers={"Content-Type": content_type})
        category = "api"
        try:
            opener = globals().get("urlopen", _safe_urlopen)
            with opener(req, timeout=45) as response:
                raw = response.read(4 * 1024 * 1024 + 1)
                if len(raw) > 4 * 1024 * 1024:
                    raise ApiError(503, category="invalid_response")
                result = json.loads(raw)
        except HTTPError as exc:
            category = "http"
            try:
                raw = exc.read(256 * 1024 + 1)
                if len(raw) > 256 * 1024:
                    raise ValueError()
                result = json.loads(raw)
            except ValueError:
                raise ApiError(exc.code, category="http") from None
        except (URLError, OSError) as exc:
            reason = exc.reason if isinstance(exc, URLError) else exc
            category = "timeout" if isinstance(reason, TimeoutError) else "network"
            raise ApiError(503, category=category) from None
        except ValueError:
            raise ApiError(503, category="invalid_response") from None
        if (not isinstance(result, dict) or type(result.get("ok")) is not bool
                or (result["ok"] and "result" not in result)):
            raise ApiError(503, category="invalid_response")
        if not result.get("ok"):
            code = result.get("error_code", 500)
            parameters = result.get("parameters")
            retry = parameters.get("retry_after", 5) if isinstance(parameters, dict) else 5
            if type(code) is not int or type(retry) is not int or retry < 0:
                raise ApiError(503, category="invalid_response")
            if method == "getFile" and code == 400 and "file is too big" in str(result.get("description", "")).lower():
                category = "telegram_size_limit"
            raise ApiError(code, retry, category=category)
        return result["result"]
    return call


def key_for(bot_id, db_path):
    folder = Path.home() / ".telegram-journal-keys"
    folder.mkdir(mode=0o700, exist_ok=True)
    path = folder / f"{bot_id}.key"
    if path.exists():
        return path.read_bytes()
    if db_path.exists():
        raise SystemExit(f"Для существующего журнала нужен прежний ключ: {path}")
    key = Fernet.generate_key()
    with path.open("xb") as f:
        f.write(key)
    return key


class Store:
    def __init__(self, db, key):
        self.db = db
        self.archive = None
        self.probe = None
        self.search = None
        self.memory = None
        self.cipher = Fernet(key)
        self.index_key = hmac.digest(base64.urlsafe_b64decode(key), b"index-v1", "sha256")
        db.executescript("""
        PRAGMA secure_delete=ON;
        CREATE TABLE IF NOT EXISTS state (k BLOB PRIMARY KEY, v BLOB NOT NULL);
        CREATE TABLE IF NOT EXISTS queue (id INTEGER PRIMARY KEY, job BLOB NOT NULL);
        CREATE TABLE IF NOT EXISTS ja_delivery (
          id INTEGER PRIMARY KEY, attempts INTEGER NOT NULL, due INTEGER NOT NULL);
        CREATE TRIGGER IF NOT EXISTS ja_delivery_remove AFTER DELETE ON queue
          BEGIN DELETE FROM ja_delivery WHERE id=OLD.id; END;
        """)
        # Older installations keep both snapshots and configuration in state.
        # Only snapshots (including markers for outgoing messages) should expire.
        with db:
            db.execute("BEGIN IMMEDIATE")
            columns = {r[1] for r in db.execute("PRAGMA table_info(state)")}
            if "expires_at" not in columns:
                db.execute("ALTER TABLE state ADD COLUMN expires_at INTEGER")
                deadline = int(time.time()) + CACHE_SECONDS
                for key_hash, blob in db.execute("SELECT k,v FROM state"):
                    value = self.unpack(blob)
                    if isinstance(value, dict) and ("body" in value or value.get("skip")):
                        db.execute("UPDATE state SET expires_at=? WHERE k=?", (deadline, key_hash))
            db.execute("CREATE INDEX IF NOT EXISTS state_expiry ON state(expires_at) WHERE expires_at IS NOT NULL")
            if not self.get("quiet_queue_migrated"):
                self.remove_legacy_previews()
                self.put(True, "quiet_queue_migrated")

    def remove_legacy_previews(self):
        # Older releases queued each text chunk and attachment separately,
        # without an event type. Keep orphan chunks whose origin is ambiguous.
        owner = self.get("owner")
        header = re.compile(r"^(?:📨 Входящее|⏳ Автоудаление) · .+ · №[0-9]+\n")
        # A message can end exactly at the chunk boundary. These are all the
        # other top-level notifications produced by the two previous releases.
        other_headers = ("✏️ Изменено · ", "🗑 Удалено · ", "Вложение до правки:",
                         "Вложение после правки:", "Привязка выполнена.", "Автоматизация ",
                         "Личная переписка с ботом открыта.", "Если в чате ", "Формат: /timer ",
                         "Журнал будет присылать ", "Предварительные копии для чата ")
        media_methods = {method for method, _ in MEDIA.values()}
        remove = []
        after_preview = False
        previous_full_chunk = False
        for job_id, blob in self.db.execute("SELECT id,job FROM queue ORDER BY id"):
            method, payload = self.unpack(blob)
            text = payload.get("text", "")
            to_owner = owner is not None and payload.get("chat_id") == owner
            continuation = after_preview and previous_full_chunk and not text.startswith(other_headers)
            preview = to_owner and method == "sendMessage" and (
                continuation or (not previous_full_chunk and header.match(text))
            )
            if preview or (to_owner and after_preview and method in media_methods):
                remove.append((job_id,))
            after_preview = bool(preview)
            previous_full_chunk = method == "sendMessage" and (
                len(text) == 1950 or (len(text) == 1951 and text.startswith("·") and not text[1:].strip())
            )
        self.db.executemany("DELETE FROM queue WHERE id=?", remove)

    def index(self, args):
        return hmac.digest(self.index_key, json.dumps(args).encode(), hashlib.sha256)

    def pack(self, value):
        return self.cipher.encrypt(json.dumps(value, ensure_ascii=False).encode())

    def unpack(self, blob):
        return json.loads(self.cipher.decrypt(blob))

    def get(self, *args):
        if self.archive and args[0] == "msg":
            # Pre-migration snapshot keys cannot be attributed to a dialog by scanning SQLite.
            owner = self.get("owner")
            if self.archive.policy(owner, args[1]):
                return None
        row = self.db.execute(
            "SELECT v FROM state WHERE k=? AND (expires_at IS NULL OR expires_at>?)",
            (self.index(args), int(time.time())),
        ).fetchone()
        return self.unpack(row[0]) if row else None

    def put(self, value, *args, expires_at=None):
        self.db.execute("REPLACE INTO state(k,v,expires_at) VALUES (?,?,?)",
                        (self.index(args), self.pack(value), expires_at))

    def put_legacy_snapshot(self, value: dict, owner: int, chat: int, mid: int, deadline: int) -> None:
        key = ("msg", chat, mid)
        self.put(value, *key, expires_at=deadline)
        if self.archive:
            self.archive.track_cache(key, owner, chat)

    def purge_expired(self):
        with self.db:
            self.db.execute("DELETE FROM state WHERE expires_at<=?", (int(time.time()),))

    def forget(self, *args):
        self.db.execute("DELETE FROM state WHERE k=?", (self.index(args),))

    def send(self, method, **payload):
        self.db.execute("INSERT INTO queue(job) VALUES (?)", (self.pack([method, payload]),))

    def say(self, owner, body):
        from journal_icons import service_icon
        # Короткая справка должна занимать один экран и при открытии кнопкой.
        # Оставляем запас для системных иконок. Длинные ответы режем безопасно для non-BMP.
        size = len(body) if 1950 < len(body) <= 3900 and len(body.encode("utf-16-le")) <= 7800 else 1950
        for start in range(0, len(body), size):
            chunk = body[start:start + size]
            style={"_journal_icon":service_icon(chunk)} if start==0 else {}
            self.send("sendMessage", chat_id=owner, text=chunk if chunk.strip() else "·" + chunk,
                      link_preview_options={"is_disabled": True}, **style)

    def deliver(self, call):
        now = int(time.time())
        if self.get("ja_send_cooldown"):
            return False
        # Preserve order within a dialog while another dialog can use the sender.
        scope_gate = """
          AND NOT EXISTS (
            SELECT 1 FROM ja_queue current
            JOIN ja_queue earlier ON earlier.scope=current.scope AND earlier.id<q.id
            JOIN ja_delivery delayed ON delayed.id=earlier.id AND delayed.due>?
            WHERE current.id=q.id)
        """ if self.archive else ""
        params = (now, now) if self.archive else (now,)
        row = self.db.execute(f"""SELECT q.id,q.job,COALESCE(d.attempts,0)
                               FROM queue q LEFT JOIN ja_delivery d ON d.id=q.id
                               WHERE (d.due IS NULL OR d.due<=?) {scope_gate}
                               ORDER BY q.id LIMIT 1""", params).fetchone()
        if not row:
            return False
        job_id, blob, attempts = row
        method, payload = self.unpack(blob)
        try:
            self.send_job(call, job_id, method, payload)
        except ApiError as exc:
            if exc.code == 401:
                raise
            now = int(time.time())
            if exc.code == 429:
                with self.db:
                    self.put(True, "ja_send_cooldown", expires_at=now + max(1, exc.retry))
                print("delivery: rate_limited", flush=True)
                return False
            attempts += 1
            if exc.code >= 500 and attempts < MAX_SEND_ATTEMPTS:
                delay = max(exc.retry, 10 * 2**attempts)
                with self.db:
                    self.db.execute("REPLACE INTO ja_delivery(id,attempts,due) VALUES (?,?,?)",
                                    (job_id, attempts, now + delay))
                print(f"delivery: retry code={exc.code} attempt={attempts} category={exc.category}", flush=True)
                return True
            print(f"delivery: failed code={exc.code} attempt={attempts} category={exc.category}", flush=True)
        with self.db:
            self.db.execute("DELETE FROM queue WHERE id=?", (job_id,))
        return True

    def send_job(self, call, job_id: int, method: str, payload: dict) -> None:
        if method == 'answerCallbackQuery':
            if payload.get('_journal_owner') == self.get('owner'):
                call(method, **{k:v for k,v in payload.items() if k != '_journal_owner'})
            return
        if "_journal_document" in payload:
            from journal_transport import document_upload
            upload = document_upload(payload)
            if upload is None:
                return
            params = {"chat_id": payload["chat_id"]}
            if isinstance(payload.get("caption"), str) and payload["caption"]:
                params["caption"] = payload["caption"]
            call("sendDocument", _upload=upload, **params)
            return
        if "_probe_result" in payload:
            upload = self.probe.upload(payload["_probe_result"]) if self.probe else None
            if upload is not None:
                call("sendDocument", chat_id=payload["chat_id"], _upload=upload)
            return
        if "_journal_ui" in payload:
            delivery = payload["_journal_ui"]
            owner = self.get("owner")
            if payload.get("chat_id") != owner or delivery["expires"] <= time.time():
                return
            for chat, deadline in delivery["sources"]:
                if deadline <= time.time() or not self.archive.access.allowed(owner, chat):
                    return
            for version,digest in delivery.get('references',[]):
                if not getattr(self.search,'deep',False):return
                source=self.search.index.read_source(version)
                if not source or source['digest']!=digest:return
            payload = {k:v for k,v in payload.items() if k != "_journal_ui"}
        payload = {k:v for k,v in payload.items() if k != "_journal_icon"}
        override = None
        try:
            override, upload = self.archive.outgoing(job_id, payload) if self.archive else (None, None)
            if override == "sendDocument":
                call(override, chat_id=payload["chat_id"], _upload=upload)
            elif override != "expired":
                if upload is None:
                    call(method, **payload)
                else:
                    try:
                        call(method, _upload=upload, **payload)
                    except ApiError as error:
                        if error.code != 400:
                            raise
                        call(method, **payload)
        except ApiError as exc:
            if method in ("editMessageText", "editMessageCaption", "editMessageReplyMarkup") and exc.code in (400,403):
                # Deleted, uneditable or already-identical card: never send a spurious media error.
                return
            if exc.code == 400 and override == "sendDocument":
                call("sendMessage", chat_id=payload["chat_id"],
                     text="Telegram отклонил отправку экспорта архива.")
            elif exc.code != 400 or method == "sendMessage":
                raise
            else:
                # Keep notification order if Telegram no longer accepts a cached file.
                call("sendMessage", chat_id=payload["chat_id"],
                     text="Telegram не смог повторно отправить вложение.")


def display(user):
    name = " ".join(filter(None, (user.get("first_name"), user.get("last_name"))))
    alias = user.get("username")
    return (name + (f" (@{alias})" if alias else "")).strip() or str(user["id"])


def format_time(stamp):
    if stamp is None:
        return "время неизвестно"
    return datetime.fromtimestamp(stamp, MOSCOW).strftime("%d.%m.%Y, %H:%M:%S")


def notification(store, owner, title, author, mid, *, details=(), quotes=()):
    from journal_renderer import notification_pages
    from journal_icons import FALLBACK,service_icon
    icon=next((key for key in ('edit','delete','deep_search','file','warning','error')
               if title.startswith(FALLBACK[key])),service_icon(title))
    for text in notification_pages(title, author, mid, details=details, quotes=quotes,
                                   fmt_time=format_time, message_chars=MESSAGE_CHARS):
        store.send("sendMessage", chat_id=owner, text=text, parse_mode="HTML",
                   link_preview_options={"is_disabled": True},_journal_icon=icon)


def snapshot(msg):
    if (msg.get("has_protected_content") or (msg.get("chat") or {}).get("has_protected_content")
            or is_ephemeral(msg) or "paid_media" in msg):
        return {"body": "[Защищённое содержимое]"}
    text = msg.get("text") or msg.get("caption") or ""
    for field, (method, label) in MEDIA.items():
        if field not in msg:
            continue
        media = msg[field]
        if isinstance(media, dict) and is_ephemeral(media):
            return {"body": "[Защищённое содержимое]"}
        if field == "photo":
            if isinstance(media, list) and any(is_ephemeral(p) for p in media if isinstance(p, dict)):
                return {"body": "[Защищённое содержимое]"}
            media = max((p for p in media if p.get("file_id")),
                        key=lambda p: p.get("width", 0) * p.get("height", 0), default={})
        if not media.get("file_id"):
            return {"body": f"[{label}: вложение недоступно]"}
        name = media.get("file_name") or media.get("emoji")
        body = label + (f" · {name}" if name else "") + ("\n" + text if text else "")
        return {"body": body, "media": [method, field, media["file_id"]]}
    if text:
        return {"body": text}
    if "poll" in msg:
        poll = msg["poll"]
        return {"body": "Опрос · " + poll["question"] + "\n" +
                "\n".join("• " + opt["text"] for opt in poll["options"])}
    if "contact" in msg:
        c = msg["contact"]
        name = " ".join(filter(None, (c.get("first_name"), c.get("last_name"))))
        return {"body": f"Контакт · {name}\n{c['phone_number']}"}
    if "location" in msg:
        loc = msg["location"]
        return {"body": f"Геопозиция · {loc['latitude']}, {loc['longitude']}"}
    return {"body": "[Тип сообщения пока не поддерживается]"}


def attachment(store, owner, record):
    if record.get("media"):
        method, field, file_id = record["media"]
        store.send(method, chat_id=owner, **{field: file_id})


def owner_command(store, owner, text):
    if text.strip() in ("/privacy", "/consent"):
        from story_bridge import handle as story_command
        story_command(store, owner, {"text": text.strip(), "from": {"id": owner}})
        return
    managed = re.fullmatch(r"/start bizChat([1-9][0-9]{0,15})", text)
    if text.strip() == "/help":
        from journal_commands import help_text
        store.say(owner,help_text())
    elif text.strip() == "/version":
        store.say(owner, f"Журнал {VERSION}.\n"
                  "Уведомления о правках и удалениях. Обычные входящие сохраняются тихо, новые архивы — 30 дней. "
                  "Memory работает постоянно; состояние голосовых — /voice_status. /help")
    elif text.split(maxsplit=1)[:1] == ["/timer"]:
        setting = re.fullmatch(r"/timer\s+([1-9][0-9]{0,15})\s+([0-9]{1,4})", text.strip())
        if not setting:
            store.say(owner, "Формат: /timer ID_чата число_дней. Число 0 возвращает обычный срок хранения. "
                      "Чтобы получить ID, открой управление ботом из нужного чата.")
            return
        chat_id, days = map(int, setting.groups())
        store.put(days * 86400, "manual_timer", chat_id)
        store.say(owner, f"Для новых сообщений чата {chat_id} учтён таймер {days} дн. Входящие сохраняются тихо."
                  if days else f"Для новых сообщений чата {chat_id} установлен обычный срок хранения.")
    elif text.startswith("/start") or text.strip() == "/connect":
        from journal_commands import onboarding
        if text.startswith("/start"):
            store.put(True, 'broadcast_started', owner)
            store.forget('broadcast_blocked', owner)
        summary = store.archive.access.summary() if store.archive else ''
        store.say(owner, onboarding(summary, stories=bool(getattr(store,"stories",None))) + (f'\nУправление открыто из диалога {managed[1]}.' if managed else ''))


def handle(store, upd, pair, call, diagnostics=None, received_at=None):
    if not isinstance(upd, dict):
        return
    owner = store.get("owner")
    if 'callback_query' in upd:
        query = upd['callback_query']
        if not isinstance(query, dict):
            return
        from story_bridge import handle_callback as story_callback
        if story_callback(store, owner, query):
            return
        if getattr(store.search,'deep',False) and store.search.callback(owner,query):
            return
        ui = getattr(store, "ui", None)
        if ui and ui.callback(owner, query):
            return
        from journal_accounts import Accounts
        if store.memory and Accounts.callback_sender(query) == owner:
            store.memory.callback(owner,query)
        return
    direct = upd.get("message", {})
    if direct:
        if not isinstance(direct, dict):
            return
        chat = direct.get("chat")
        sender = direct.get("from")
        if not isinstance(chat, dict) or not isinstance(sender, dict):
            return
        if chat.get("type") != "private" or sender.get("id") != chat.get("id"):
            return
        raw_text = direct.get("text")
        text = raw_text if isinstance(raw_text, str) else ""
        if owner is None and isinstance(pair, str) and (text == "/start " + pair or text == "/pair " + pair):
            store.put(chat["id"], "owner")
            from journal_commands import onboarding
            store.say(chat["id"], onboarding("Привязка выполнена."))
        elif chat.get("id") == owner:
            if text.strip().startswith(("/stories", "/story_event", "/login", "/privacy", "/consent")):
                from story_bridge import handle as story_command
                if story_command(store, owner, direct):
                    return
            ui = getattr(store, "ui", None)
            if ui and (ui.input(owner, text) or ui.command(owner, text)):
                return
            from journal_commands import dispatch
            if dispatch(store,owner,text,owner_command):return
            if store.memory and store.memory.command(owner, text):
                return
            if store.search and store.search.command(owner, text):
                return
            if store.probe and store.probe.command(text):
                return
            if store.archive and store.archive.command(owner, text):
                return
            response = diagnostics.command(text.strip()) if diagnostics else None
            if response is None:
                owner_command(store, owner, text)
            else:
                store.say(owner, response)
        return
    if not owner:
        return
    if "business_connection" in upd:
        conn = upd["business_connection"]
        if not isinstance(conn, dict):
            return
        user = conn.get("user") if isinstance(conn.get("user"), dict) else {}
        if user.get("id") == owner:
            if store.archive and not store.archive.access.remember(conn, received_at or time.time()):
                return
            if not store.archive:
                if not isinstance(conn.get("id"), str) or not isinstance(conn.get("is_enabled"), bool):
                    return
                store.put(conn["is_enabled"], "conn", conn["id"])
            store.say(owner, "Автоматизация подключена." if conn.get("is_enabled") else "Автоматизация отключена.")
        return
    kind = next((name for name in UPDATES[2:] if name in upd), None)
    if not kind:
        return
    msg = upd[kind]
    if not isinstance(msg, dict):
        return
    cid, chat = msg.get("business_connection_id"), msg.get("chat")
    if not isinstance(cid, str) or not cid or not isinstance(chat, dict):
        return
    if chat.get("type") != "private" or chat.get("id") == owner:
        return
    active = store.get("conn", cid)
    if active is None:
        try:
            conn = call("getBusinessConnection", business_connection_id=cid)
        except ApiError as exc:
            if exc.code in (400, 403):
                return
            raise
        if not isinstance(conn, dict) or not isinstance(conn.get("user"), dict):
            return
        active = conn["user"].get("id") == owner and conn.get("is_enabled") is True
        if store.archive:
            if not store.archive.access.remember(conn, received_at or time.time()):
                return
        else:
            if not isinstance(conn.get("id"), str):
                return
            store.put(active, "conn", cid)
    if not active:
        return
    observed = time.time() if received_at is None else received_at
    if store.probe and store.probe.observe(kind, msg, observed):
        return
    if store.archive and store.archive.route(owner, kind, msg, observed):
        return
    boundary = store.archive.queue_boundary() if store.archive else None
    handle_legacy(store, owner, kind, msg, observed)
    if boundary is not None and kind != "business_message":
        store.archive.tag(boundary, store.archive.scope(owner, chat["id"]), int(observed) + CACHE_SECONDS)


def handle_legacy(store: Store, owner: int, kind: str, msg: dict, observed: float) -> None:
    cid, chat = msg["business_connection_id"], msg["chat"]
    # Business connection IDs may change when permissions change. This database
    # handles one bound owner, so the chat and message IDs identify the archive.
    prefix = ("msg", chat["id"])
    if kind == "deleted_business_messages":
        deletion_seen = observed
        for mid in msg["message_ids"]:
            old = store.get(*prefix, mid)
            if old is None:
                notification(store, owner, "🗑 Сообщение удалено",
                             f"Чат: {display(chat)} · автор неизвестен", mid,
                             details=(("Удаление зафиксировано", deletion_seen),),
                             quotes=(("", "Копии нет. Время отправки неизвестно."),))
            elif not old.get("skip"):
                notification(store, owner, "🗑 Сообщение удалено", old["sender"], mid,
                             details=(("Отправлено", old.get("sent_at")),
                                      ("Удаление зафиксировано", deletion_seen)),
                             quotes=(("", old["body"]),))
                attachment(store, owner, old)
            # Keep a bounded tombstone: replaying deletion must not notify again.
            store.put_legacy_snapshot({"skip": True, "deleted": True}, owner, chat["id"], mid,
                                      int(observed) + CACHE_SECONDS)
        return
    mid = msg["message_id"]
    if not mid or is_ephemeral(msg):
        return
    old = store.get(*prefix, mid)
    if old and old.get("deleted"):
        return
    deadline = int(time.time()) + CACHE_SECONDS
    timer_key = ("auto_delete", cid, chat["id"])
    timer_change = msg.get("message_auto_delete_timer_changed")
    if timer_change is not None:
        store.put(timer_change["message_auto_delete_time"], *timer_key)
        store.forget("manual_timer", chat["id"])
        store.put_legacy_snapshot({"skip": True}, owner, chat["id"], mid, deadline)
        return
    sender = msg.get("from", {})
    if sender.get("id") != chat["id"] or sender.get("is_bot") or msg.get("sender_business_bot"):
        store.put_legacy_snapshot({"skip": True}, owner, chat["id"], mid, deadline)
        return
    new = snapshot(msg)
    new["sender"] = display(sender)
    new["sent_at"] = (old or {}).get("sent_at") or msg.get("date")
    if kind == "business_message":
        timer = store.get("manual_timer", chat["id"])
        if timer is None:
            timer = store.get(*timer_key) or 0
    else:
        timer = (old or {}).get("timer", 0)
    if timer:
        new["timer"] = timer
        deadline = max(deadline, msg["date"] + timer + 86400)
    store.put_legacy_snapshot(new, owner, chat["id"], mid, deadline)
    if kind != "edited_business_message" or old == new:
        return
    previous = old["body"] if old and "body" in old else "[Предыдущая версия не получена]"
    notification(store, owner, "✏️ Сообщение изменено", new["sender"], mid,
                 quotes=((f"Было · отправлено {format_time(new['sent_at'])}", previous),
                         (f"Стало · изменено {format_time(msg.get('edit_date'))}", new["body"])))
    if old and old.get("media") and old["media"] != new.get("media"):
        store.say(owner, "Вложение до правки:")
        attachment(store, owner, old)
        if new.get("media"):
            store.say(owner, "Вложение после правки:")
    attachment(store, owner, new)


def read_token():
    token = os.environ.get("BOT_TOKEN", "").strip()
    if token:
        return token
    token_path = Path(__file__).resolve().with_name(".bot-token")
    try:
        token = token_path.read_text(encoding="utf-8-sig").strip()
    except FileNotFoundError:
        if not sys.stdin.isatty():
            raise SystemExit("Сохрани токен в файле .bot-token рядом с bot.py и перезапусти бота.")
        token = getpass.getpass("Токен от BotFather (ввод скрыт): ").strip()
    except (OSError, UnicodeError):
        raise SystemExit("Не удалось прочитать .bot-token. Сохрани файл как обычный текст UTF-8.") from None
    if not token:
        raise SystemExit("Токен пуст. Сохрани токен от BotFather в .bot-token одной строкой.")
    return token


def open_profile(path, key, diagnostics=None, fetch=None):
    db = sqlite3.connect(path, timeout=5)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA busy_timeout=5000")
    store = Store(db, key)
    archive = DialogArchive(store, MEDIA, notification, format_time, path.parent)
    from deep_search import DeepSearch
    store.search = DeepSearch(store, notification, format_time)
    store.memory = JournalMemory(store, archive, format_time)
    from voice_memory import VoiceProfile
    store.voice = VoiceProfile(store, path.parent)
    from journal_ui import JournalUI
    store.ui = JournalUI(store)
    if diagnostics:
        store.probe = ReplyMediaProbe(store, diagnostics.test_chat, fetch)
    return Account(store, diagnostics)


def run():
    os.umask(0o077)
    token = read_token()
    call = telegram(token)
    me = call("getMe")
    if me.get("can_connect_to_business") is not True:
        raise SystemExit("В BotFather нужно включить подключение бота к аккаунтам Telegram.")
    lock_path = Path(__file__).resolve().with_name(f"journal-{me['id']}.lock")
    with lock_path.open("a") as process_lock:
        try:
            fcntl.flock(process_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("Другой процесс Journal уже работает в этом каталоге.") from None
        run_connected(token, call, me)


def run_connected(token, call, me):
    import asyncio
    from journal_runtime import serve
    path = Path(__file__).resolve().with_name(f"journal-{me['id']}.sqlite3")
    asyncio.run(serve(sys.modules[__name__], token, me, path, key_for(me['id'], path)))


def run_connected_legacy(token, call, me):
    bot_id = me["id"]
    path = Path(__file__).resolve().with_name(f"journal-{bot_id}.sqlite3")
    fetch = lambda file_id, limit: fetch_file(call, token, file_id, limit)
    diagnostics = Diagnostics.from_file(path.with_name(".journal-debug-chat"))
    primary = open_profile(path, key_for(bot_id, path), diagnostics, fetch)

    def open_account(owner, existing):
        folder = path.with_name(f"accounts-{bot_id}")
        folder.mkdir(mode=0o700, exist_ok=True)
        profile_path = folder / f"journal-{bot_id}-{owner}.sqlite3"
        if existing and not profile_path.is_file():
            raise RuntimeError("Registered Journal database is missing")
        profile = open_profile(profile_path, key_for(f"{bot_id}-{owner}", profile_path))
        if profile.store.get("owner") is None and not existing:
            with profile.store.db:
                profile.store.put(owner, "owner")
        return profile

    accounts = Accounts(primary.store, primary, open_account, handle, ApiError, UPDATES[2:])
    print(f"Журнал {VERSION}. Бот запущен.", flush=True)
    try:
        while True:
            wait = accounts.tick(call, fetch, DELIVERY_SLICE_SECONDS)
            cursor = primary.store.get("cursor")
            offset = cursor[0] if cursor and time.time() - cursor[1] < 6 * 86400 else 0
            try:
                for upd in call("getUpdates", offset=offset, timeout=wait, allowed_updates=UPDATES):
                    accounts.process(upd, call, time.time())
            except ApiError as exc:
                if exc.code in (401, 409):
                    raise
                print(f"Получение обновлений отложено (код {exc.code}, категория {exc.category}).", flush=True)
                time.sleep(max(1, exc.retry))
    finally:
        accounts.close()


if __name__ == "__main__":
    try:
        run()
    except KeyboardInterrupt:
        pass
    except ApiError as err:
        raise SystemExit(f"Telegram вернул код {err.code}. Проверь токен, сеть и отсутствие другого процесса или webhook.")
