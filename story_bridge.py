"""Канал личных уведомлений. Секрет Telegram остаётся на устройстве."""
import base64
import json
import os
import re
import time
from datetime import datetime, timezone

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

PREFIX = "/story_event "
TTL = 86400
STATE = "story_bridge_v1"


def encode(b):
    return base64.urlsafe_b64encode(b).decode()


def decode(s):
    return base64.b64decode(s, altchars=b"-_", validate=True)


def cipher(key, public, owner):
    shared = key.exchange(X25519PublicKey.from_public_bytes(public))
    info = f"Journal/story/1/{owner}".encode()
    return AESGCM(HKDF(algorithm=hashes.SHA256(), length=32, salt=None,
                       info=info).derive(shared))


def seal(public, owner, event):
    key = X25519PrivateKey.generate()
    nonce = os.urandom(12)
    data = json.dumps(event, ensure_ascii=False, separators=(",", ":")).encode()
    body = cipher(key, decode(public), owner).encrypt(nonce, data, None)
    return PREFIX + encode(key.public_key().public_bytes_raw() + nonce + body)


def stamp(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%d.%m.%Y %H:%M UTC")


def valid(event, now):
    if not isinstance(event, list) or len(event) != 7:
        return False
    story, uid, name, username, viewed, detected, expiry = event
    return (all(type(v) is int for v in (story, uid, viewed, detected, expiry))
            and 0 < story < 2**31 and 0 < uid < 2**52
            and isinstance(name, str) and len(name) <= 100
            and isinstance(username, str) and re.fullmatch(r"[a-zA-Z0-9_]{0,32}", username)
            and now-600 <= detected <= now+30 and detected < expiry <= detected+172800
            and now < expiry and (viewed == 0 or detected-172800 <= viewed <= detected))


def receive(store, owner, text, state, now):
    if not state or len(text) > 1600:
        return
    try:
        raw = decode(text[len(PREFIX):])
        key = X25519PrivateKey.from_private_bytes(decode(state["key"]))
        data = cipher(key, raw[:32], owner).decrypt(raw[32:44], raw[44:], None)
        event = json.loads(data)
    except (ValueError, InvalidTag, RecursionError):
        return
    if not valid(event, now):
        return
    story, uid, name, username, viewed, detected, expiry = event
    marker = (STATE, owner, story, uid, viewed)
    if store.get(*marker):
        return
    # Никогда не используем присланное имя как разметку или ссылку.
    safe = re.sub(r"[^\w \-]", "", name).strip() or "Имя недоступно"
    link = f"\nhttps://t.me/{username}" if username else ""
    when = stamp(viewed) if viewed else "время недоступно"
    body = (f"История №{story} · запись больше не видна\n{safe} · ID {uid}{link}\n"
            f"Просмотр — {when}\nОбнаружено — {stamp(detected)}\n"
            "Записи нет в двух полных списках подряд. Причина неизвестна.")
    store.send("sendMessage", chat_id=owner, text=body, protect_content=True,
               link_preview_options={"is_disabled": True})
    store.put(True, *marker, expires_at=expiry)
    state["last"] = detected
    store.put(state, STATE, owner, expires_at=state["end"])


def handle(store, owner, msg):
    text = msg.get("text", "").strip()
    if not (text in ("/stories", "/stories_on", "/stories_off") or text.startswith(PREFIX)):
        return False
    if (msg.get("forward_origin") or msg.get("forward_date") or msg.get("via_bot")
            or msg.get("sender_chat") or msg.get("from", {}).get("is_bot")):
        return True
    now = int(time.time())
    state = store.get(STATE, owner)
    if text.startswith(PREFIX):
        receive(store, owner, text, state, now)
    elif text == "/stories_off":
        store.forget(STATE, owner)
        store.say(owner, "Story Insights отключён. Завершите клиент сочетанием Ctrl+C.")
    elif text == "/stories_on":
        key = X25519PrivateKey.generate()
        end = now + TTL
        store.put(dict(key=encode(key.private_bytes_raw()), end=end), STATE, owner, expires_at=end)
        store.send("sendMessage", chat_id=owner, protect_content=True,
                   text="Приём событий разрешён на 24 часа. Запустите клиент Story Insights "
                        "и укажите @имя этого бота. Для отключения — /stories_off.\n"
                        f"SI1 {owner} {end} {encode(key.public_key().public_bytes_raw())}")
    else:
        status = "Приём выключен." if not state else "Приём до " + stamp(state["end"]) + "."
        if state and state.get("last"):
            status += " Последнее событие — " + stamp(state["last"]) + "."
        store.say(owner, "Story Insights · мои истории\n" + status +
                  "\nДля подключения нажмите /stories_on и запустите клиент на своём компьютере. "
                  "После двух полных проверок он сообщит об исчезновении ранее видимой записи. "
                  "Причина неизвестна. Коды входа и пароли боту не отправляйте.\n"
                  "Отключить — /stories_off\n"
                  "https://github.com/Lev1nskiy/telegram-journal/blob/feature/story-insights-253/docs/STORY_INSIGHTS.md")
    return True
