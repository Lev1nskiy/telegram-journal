"""Экран личного чата. Содержимое карточек и фильтры остаются в родных сессиях."""
import re
import secrets
import time

from journal_accounts import Accounts
from journal_commands import REGISTRY

NAV = frozenset("start help connect stories privacy consent version dialogs tasks reminders settings "
                "briefing files search voice_status runtime_status archive_privacy search_status "
                "files_chat tasks_clear search_next files_next files_stop search_stop timezone".split()) & REGISTRY.keys()
ROOT = (("Поиск", "search"), ("Файлы", "files"), ("Задачи", "tasks"), ("Диалоги", "dialogs"),
        ("Истории", "stories"), ("Напоминания", "reminders"), ("Настройки", "settings"),
        ("Подключение", "connect"), ("Справка", "help"), ("Версия", "version"))
KNOWN = frozenset(REGISTRY) | {"login_2fa", "timer"}
ARG_COMMANDS = frozenset({"start", "timer"} | {name for name, item in REGISTRY.items() if item.syntax})
NEW_MESSAGES = frozenset(("sendMessage", "sendPhoto", "sendVideo", "sendDocument", "sendAudio",
                          "sendVoice", "sendAnimation", "sendMediaGroup"))
TTL = 30 * 86400
COMMAND_RE = re.compile(r"/([A-Za-z0-9_]{1,32})(?:@[A-Za-z0-9_]{1,32})?")


def current(store, owner, bot):
    state = store.get("screen", bot, owner) or {}
    if (state.get("owner"), state.get("chat_id"), state.get("bot")) == (owner, owner, bot):
        return state
    return {}


def clean_id(message, owner, allowed=None):
    if not isinstance(message, dict):
        return None
    mid = message.get("message_id")
    text = message.get("text")
    if not (type(owner) is int and type(mid) is int and not isinstance(mid, bool) and mid > 0
            and Accounts.private_sender(message) == owner and isinstance(text, str) and text.startswith("/")):
        return None
    parts = text.split(maxsplit=1)
    match = COMMAND_RE.fullmatch(parts[0])
    if not match:
        return None
    name = match.group(1)
    has_args = len(parts) > 1
    if allowed is not None:
        if name not in allowed:
            return None
    elif name not in KNOWN or (has_args and name not in ARG_COMMANDS):
        return None
    entities = message.get("entities") or []
    if entities:
        if not isinstance(entities, list) or not isinstance(entities[0], dict):
            return None
        first = entities[0]
        if first.get("type") != "bot_command" or first.get("offset") != 0:
            return None
        if any(not isinstance(item, dict) for item in entities):
            return None
    if any(k in message for k in (
            "forward_origin", "forward_date", "business_connection_id", "sender_business_bot",
            "reply_to_message", "external_reply", "quote", "via_bot", "sender_chat", "photo",
            "video", "document", "audio", "voice", "caption", "video_note", "attachment")):
        return None
    return mid


def _seen(state):
    value = state.get("seen_id")
    if type(value) is int and not isinstance(value, bool) and value > 0:
        return value
    mid = state.get("message_id")
    return mid if type(mid) is int and not isinstance(mid, bool) and mid > 0 else 0


def mark_stale(store, owner, bot, message_id=None):
    """The saved screen is no longer the last visible message in the chat."""
    state = current(store, owner, bot)
    if not state:
        return
    seen = _seen(state)
    if type(message_id) is int and not isinstance(message_id, bool) and message_id > 0:
        seen = max(seen, message_id)
    if state.get("stale") is True and state.get("seen_id") == seen:
        return
    updated = dict(state, stale=True, seen_id=seen)
    store.put(updated, "screen", bot, owner, expires_at=int(time.time()) + TTL)


def external_delivered(store, owner, bot, method, result):
    """Record a non-screen outgoing message so the next screen is sent below it."""
    if method not in NEW_MESSAGES or not isinstance(result, dict):
        return
    if (result.get("chat") or {}).get("id") != owner:
        return
    mid = result.get("message_id")
    if type(mid) is not int or isinstance(mid, bool) or mid <= 0:
        return
    state = current(store, owner, bot)
    if not state or mid == state.get("message_id"):
        return
    mark_stale(store, owner, bot, mid)


def begin(store, owner, bot, update):
    direct = update.get("message") or {}
    query = update.get("callback_query") or {}
    if not (direct or query):
        return update, None
    state = current(store, owner, bot)
    section = state.get("section", "start")
    stack = list(state.get("history", []))
    command = None
    cleanup = None
    direct_mid = None
    if query:
        if Accounts.callback_sender(query, bot) != owner:
            return {}, None
        data = query.get("data") or ""
        mid = query["message"].get("message_id")
        if not isinstance(data, str):
            return {}, None
        same = bool(state and mid == state["message_id"])
        control = data.startswith("jx:")
        if not control and (not same or not data.startswith(("ju:", "ds:", "sl:"))):
            return update, None
        valid = same and data in state.get("buttons", [])
        if control or not valid:
            store.send("answerCallbackQuery", callback_query_id=query["id"], _journal_owner=owner,
                       text="" if valid else "Экран обновился. Используйте актуальные кнопки или /start.")
        if not valid:
            return {}, None
        if not control:
            return update, dict(section=section, history=stack, source=state["revision"])
        command = data.split(":")[-1]
        if command in ("back", "cancel"):
            command = stack.pop() if stack else "start"
            section = command
        if command not in NAV:
            return {}, None
        update = dict(update_id=update["update_id"], message={"from":query["from"],
                      "chat":query["message"]["chat"], "text":"/"+command})
    else:
        if Accounts.private_sender(direct) != owner or "business_connection_id" in direct:
            return update, None
        cleanup = clean_id(direct, owner)
        direct_mid = direct.get("message_id")
        direct_mid = direct_mid if type(direct_mid) is int and not isinstance(direct_mid, bool) and direct_mid > 0 else None
        if state and direct_mid is not None:
            seen = _seen(state)
            if (seen and direct_mid > seen + 1) or cleanup is None:
                # Unknown message between updates (e.g. an announcement), or a
                # visible non-command message: the old screen is no longer last.
                mark_stale(store, owner, bot, direct_mid)
        text = direct.get("text")
        if not isinstance(text, str) or not text.strip():
            return update, None
        parts = text.split()
        name = parts[0][1:] if parts[0].startswith("/") else ""
        name = name.split("@", 1)[0]
        if name in NAV or name == "login":
            command = name
        elif not name and (store.get("ds_input", owner) or store.get("ui_input", owner)):
            return update, dict(section=section, history=stack, cleanup=None, source=None, seen_id=direct_mid)
        elif name in KNOWN and cleanup is not None:
            pass
        else:
            return update, None
    if command:
        if command not in ("search_next","files_next","files_chat","search_stop","files_stop"):
            store.forget("ds_input", owner)
            store.forget("ui_input", owner)
        if command == "start":
            stack = []
        elif section != command and section in NAV and section not in ("tasks_clear","search_next","files_next"):
            stack = stack[:stack.index(section)] if section in stack else stack
            stack.append(section)
        section = command
    return update, dict(section=section, history=stack[-12:], cleanup=cleanup,
                        source=state["revision"] if query else None,
                        seen_id=None if query else direct_mid)


def capture(store, owner, bot, boundary, context):
    for job, blob in store.db.execute("SELECT id,job FROM queue WHERE id>? ORDER BY id", (boundary,)).fetchall():
        method, payload = store.unpack(blob)
        if method == "answerCallbackQuery":
            store.db.execute("INSERT OR REPLACE INTO jr_priority VALUES (?,?,?)", (job,-20,time.time()))
            continue
        if not context or method not in ("sendMessage","editMessageText") or payload.get("chat_id") != owner:
            continue
        if "_story_epoch" in payload or "_morning_briefing" in payload or not payload.get("text"):
            continue
        if method == "editMessageText" and payload.get("message_id") != current(store,owner,bot).get("message_id"):
            continue
        payload["_screen"] = context
        store.db.execute("UPDATE queue SET job=? WHERE id=?", (store.pack([method,payload]), job))
        context = None


def build(store, owner, bot, method, payload):
    payload = dict(payload)
    meta = payload.pop("_screen")
    old = current(store, owner, bot)
    if payload["chat_id"] != owner or (meta.get("source") and meta["source"] != old.get("revision")):
        return None
    if old:
        seen_meta = meta.get("seen_id")
        seen_old = _seen(old)
        newer = (type(seen_meta) is int and not isinstance(seen_meta, bool) and seen_meta > 0
                 and seen_old > 0 and seen_meta > seen_old + 1)
        if (old.get("stale") is True or newer) and not meta.get("replacement"):
            # The old interface is above another chat message (for example a
            # release announcement). Send a fresh screen at the bottom and
            # retire the stale one after the new message is confirmed.
            meta["replacement"] = True
            retired = old.get("message_id")
            if type(retired) is int and not isinstance(retired, bool) and retired > 0:
                meta["retire"] = retired
        if not meta.get("replacement"):
            method = "editMessageText"
            payload["message_id"] = old["message_id"]
        else:
            method = "sendMessage"
            payload.pop("message_id", None)
    nonce = secrets.token_hex(7)
    def key(label, action):
        return dict(text=label, callback_data=f"jx:{nonce}:{action}")
    rows = list((payload.get("reply_markup") or {}).get("inline_keyboard") or [])
    if meta["section"] == "start":
        rows += [[key(label,name) for label,name in ROOT[i:i+2] if name in NAV] for i in range(0,len(ROOT),2)]
    else:
        if meta["section"] == "help":
            rows += [[key("Конфиденциальность","privacy"), key("Согласие","consent")],
                     [key("Голосовые","voice_status"),key("Состояние","runtime_status")]]
        row = []
        if not any("назад" in btn["text"].lower() for r in rows for btn in r):
            row.append(key("← Назад","back"))
        if store.get("ui_input",owner) or store.get("ds_input",owner):
            row.append(key("Отмена","cancel"))
        row.append(key("Главная","start"))
        rows.append(row)
    payload["reply_markup"] = {"inline_keyboard": rows}
    return method, payload


def delivered(store, owner, bot, meta, params, result):
    if not isinstance(result,dict) or (result.get("chat") or {}).get("id") != owner:
        return
    mid = result.get("message_id")
    if type(mid) is not int or mid <= 0 or params.get("message_id",mid) != mid:
        return
    old = current(store,owner,bot)
    buttons = [b["callback_data"] for row in params["reply_markup"]["inline_keyboard"]
               for b in row if "callback_data" in b]
    # При замене удалённого сообщения переназначаем только показанную ревизию.
    for token, rev in {(v[1],v[2]) for item in buttons if (v:=item.split(':'))[0]=='ju' and len(v)==4}:
        card = store.get('ui_card',owner,token)
        if (card and card.get('owner')==owner and str(card.get('revision'))==rev
                and card.get('message') in (None,mid,old.get('message_id'))):
            card['message']=mid
            store.put(card,'ui_card',owner,token,expires_at=card['expires'])
    now = int(time.time())
    revision = old.get("revision",0) + 1
    seen = _seen(old)
    if type(meta.get("seen_id")) is int and not isinstance(meta.get("seen_id"), bool) and meta["seen_id"] > 0:
        seen = max(seen, meta["seen_id"])
    seen = max(seen, mid)
    store.put(dict(owner=owner, chat_id=owner, bot=bot, message_id=mid, section=meta["section"],
                   history=meta["history"], buttons=buttons, revision=revision, updated=now,
                   stale=False, seen_id=seen, kind="text"), "screen",bot,owner,expires_at=now+TTL)
    cleanup = meta.get("cleanup")
    if cleanup and cleanup != mid:
        store.send("deleteMessage",chat_id=owner,message_id=cleanup)
    retired = meta.get("retire")
    if type(retired) is int and not isinstance(retired, bool) and retired > 0 and retired != mid and retired != cleanup:
        store.send("deleteMessage", chat_id=owner, message_id=retired)
