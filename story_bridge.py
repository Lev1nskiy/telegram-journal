"""Управление серверными сессиями. Только личный профиль Journal."""
import hmac
import json
import os
import re
import secrets
import shutil
from pathlib import Path
import sqlite3
import threading
import time
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

RESERVE = 512 * 1024**2
OFFER_SECONDS = 300
QR_SECONDS = 100
WARNING = (
    "На данный момент Story Insights поддерживает только аккаунты Telegram без включённой "
    "двухфакторной аутентификации (облачного пароля).\n\n"
    "Это ограничение связано с особенностями авторизации Telegram. Если на вашем аккаунте "
    "включена двухфакторная аутентификация, подключение функции недоступно.\n\n"
    "Telegram Journal не запрашивает и не хранит ваш облачный пароль. Мы рекомендуем сохранять "
    "действующие настройки безопасности аккаунта"
)
CONSENT = (
    "Story Insights · мои истории\n"
    "⚠️ Ограничение совместимости\n\n"
    + WARNING + "\n\n"
    "Journal создаст на сервере пользовательский сеанс Telegram с широкими правами. "
    "Он будет проверять доступные просмотры ваших активных, профильных, закреплённых и архивных историй и присылать уведомления "
    "об исчезновении ранее видимых записей. Скрытые изначально просмотры недоступны. "
    "Ключ сеанса и данные сравнения хранятся на сервере в зашифрованном виде. "
    "Уведомления остаются в Telegram. Для отзыва — /stories_off и Настройки → Устройства."
)
LOGIN_PROMPT = (
    CONSENT + "\n\n"
    "Нажмите «Подключить аккаунт», чтобы получить официальный QR-код Telegram. "
    "Для сканирования понадобится второй экран."
)
TWO_FA_MESSAGE = (
    "Подключение Story Insights недоступно.\n\n"
    "На вашем аккаунте включена двухфакторная аутентификация. В текущей версии Telegram Journal "
    "такие аккаунты не поддерживаются из-за ограничений механизма авторизации Telegram.\n\n"
    "Ваши данные и настройки безопасности не были изменены"
)
TWO_FA_NOTICE = TWO_FA_MESSAGE
OFF = (
    "Наблюдение остановлено. Проверьте Настройки → Устройства в Telegram. "
    "Если остался сеанс Journal Story Insights, завершите его там."
)


class Vault:
    """Отдельная БД вне копий приложения. Идентификатор профиля входит в AEAD."""
    def __init__(self, path, key, bot_id):
        if len(key) != 32:
            raise ValueError("STORY_KEY")
        self.key = key
        self.root = Path(path).parent
        self.bot = str(bot_id).encode()
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, timeout=1, check_same_thread=False)
        self.db.execute("PRAGMA secure_delete=ON")
        self.db.execute("CREATE TABLE IF NOT EXISTS profiles(k BLOB PRIMARY KEY, due INTEGER, data BLOB)")

    def index(self, owner):
        return hmac.digest(self.key, self.bot + b"/" + str(owner).encode(), "sha256")

    def decrypt(self, k, raw):
        data = json.loads(AESGCM(self.key).decrypt(raw[:12], raw[12:], k))
        if self.index(data["owner"]) != k:
            raise ValueError("STORY_PROFILE")
        return data

    def get(self, owner):
        k = self.index(owner)
        with self.lock:
            row = self.db.execute("SELECT data FROM profiles WHERE k=?", (k,)).fetchone()
            return self.decrypt(k, row[0]) if row else None

    def put(self, data, delay=0):
        k = self.index(data["owner"])
        nonce = os.urandom(12)
        plain = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()
        if len(plain) > 1024 * 1024:
            raise ValueError("STORY_BUDGET")
        blob = nonce + AESGCM(self.key).encrypt(nonce, plain, k)
        with self.lock, self.db:
            self.db.execute("REPLACE INTO profiles VALUES (?,?,?)", (k, int(time.time()) + delay, blob))

    def remove(self, owner):
        with self.lock, self.db:
            self.db.execute("DELETE FROM profiles WHERE k=?", (self.index(owner),))

    def commit(self, data, delay=0, *, delete=False):
        with self.lock:
            current = self.get(data["owner"])
            if not current or current["epoch"] != data["epoch"]:
                return False
            if delete:
                self.remove(data["owner"])
            else:
                self.put(data, delay)
            return True

    def due(self, busy, capacity):
        with self.lock:
            rows = self.db.execute("SELECT k,data FROM profiles WHERE due<=? ORDER BY due,k LIMIT ?",
                                   (int(time.time()), capacity + len(busy))).fetchall()
            result = []
            for k, blob in rows:
                if k in busy:
                    continue
                try:
                    result.append(self.decrypt(k, blob))
                except Exception:
                    with self.db:
                        self.db.execute("UPDATE profiles SET due=? WHERE k=?", (int(time.time()) + 300, k))
                    continue
                if len(result) >= capacity:
                    break
            return result

    def prune(self, owner):
        """Удаляет только истёкшие временные заявки, не затрагивая watch/revoke."""
        with self.lock:
            state = self.get(owner)
            if state and state.get("mode") in ("personal", "confirm") and state.get("until", 0) <= time.time():
                self.remove(owner)
                return None
            return state

    def offer_login(self, owner):
        """Создаёт заявку на предупреждение до формирования QR."""
        with self.lock:
            state = self.prune(owner)
            if state:
                mode = state.get("mode")
                if mode == "confirm":
                    token = secrets.token_hex(6)
                    self.put(dict(owner=owner, epoch=secrets.token_hex(16), mode="confirm",
                                  offer=token, until=time.time() + OFFER_SECONDS), OFFER_SECONDS + 1)
                    return True, token, LOGIN_PROMPT
                if mode == "watch":
                    return False, None, "Аккаунт уже подключён. Состояние — /stories."
                if mode == "revoke":
                    return False, None, "Отзыв сеанса уже выполняется."
                return False, None, "QR-код уже сформирован. Состояние — /stories."
            if shutil.disk_usage(self.root).free < RESERVE:
                return False, None, "Временно недостаточно места на сервере. Повторите вход позже."
            token = secrets.token_hex(6)
            self.put(dict(owner=owner, epoch=secrets.token_hex(16), mode="confirm",
                          offer=token, until=time.time() + OFFER_SECONDS), OFFER_SECONDS + 1)
            return True, token, LOGIN_PROMPT

    def confirm_login(self, owner, token):
        """Одноразово превращает подтверждённое предупреждение в запрос QR."""
        with self.lock:
            state = self.get(owner)
            now = time.time()
            if state and state.get("mode") == "confirm" and state.get("until", 0) <= now:
                self.remove(owner)
                return "expired"
            if not state:
                return "expired"
            mode = state.get("mode")
            if mode == "watch":
                return "connected"
            if mode == "revoke":
                return "revoking"
            if mode == "qr":
                return ("qr_pending" if token and state.get("offer")
                        and hmac.compare_digest(str(state["offer"]), str(token)) else "stale")
            if (mode != "confirm" or not token or not state.get("offer")
                    or not hmac.compare_digest(str(state["offer"]), str(token))):
                return "stale"
            if shutil.disk_usage(self.root).free < RESERVE:
                return "space"
            self.put(dict(owner=owner, epoch=secrets.token_hex(16), mode="qr",
                          offer=token, until=now + QR_SECONDS), 0)
            return "started"

    def cancel_login(self, owner, token):
        """Отменяет предупреждение или ожидающий QR, очищая временный профиль."""
        with self.lock:
            state = self.get(owner)
            if not state:
                return "expired"
            mode = state.get("mode")
            if mode in ("personal", "confirm", "qr") and state.get("until", 0) <= time.time():
                self.remove(owner)
                return "expired"
            if mode == "watch":
                return "connected"
            if mode == "revoke":
                return "revoking"
            if mode in ("confirm", "qr"):
                if (not token or not state.get("offer")
                        or not hmac.compare_digest(str(state["offer"]), str(token))):
                    return "stale"
                self.remove(owner)
                return "cancelled"
            return "stale"

    def revoke_login(self, owner, token):
        """Запускает отзыв только из активного watch-профиля по его UI-токену."""
        with self.lock:
            state = self.get(owner)
            if not state:
                return "expired"
            if state.get("mode") == "revoke":
                return "revoking"
            if state.get("mode") != "watch" or not state.get("session"):
                return "stale"
            if (not token or not state.get("offer")
                    or not hmac.compare_digest(str(state["offer"]), str(token))):
                return "stale"
            self.put(dict(owner=owner, epoch=secrets.token_hex(16), mode="revoke",
                          session=state["session"]))
            return "revoking"

    def authorize(self, owner, revoke=False, personal=False):
        with self.lock:
            state = self.get(owner)
            if revoke:
                if state and state.get("session"):
                    self.put(dict(owner=owner, epoch=secrets.token_hex(16), mode="revoke",
                                  session=state["session"]))
                else:
                    self.remove(owner)
                return OFF
            if state and state.get("mode") == "personal" and state["until"] <= time.time():
                self.remove(owner)
                state = None
            if state and state.get("mode") == "confirm" and state.get("until", 0) <= time.time():
                self.remove(owner)
                state = None
            if state:
                return "Уже есть запрос или сеанс. Состояние — /stories."
            if shutil.disk_usage(self.root).free < RESERVE:
                return "Временно недостаточно места на сервере. Повторите вход позже."
            token = secrets.token_hex(6)
            if personal:
                self.put(dict(owner=owner, epoch=secrets.token_hex(16), mode="personal",
                              offer=token, until=time.time() + OFFER_SECONDS), OFFER_SECONDS + 1)
                return "Ожидается подтверждение входа."
            self.put(dict(owner=owner, epoch=secrets.token_hex(16), mode="qr",
                          offer=token, until=time.time() + QR_SECONDS))
            return "Запрошен QR. Сканируйте только свой код через Telegram → Устройства. Не пересылайте его."


def _send_warning(store, owner, token, message):
    reply_markup = {"inline_keyboard": [[
        {"text": "✓ Подключить аккаунт", "callback_data": f"sl:{token}:connect"},
        {"text": "← Отмена", "callback_data": f"sl:{token}:cancel"},
    ]]}
    store.send("sendMessage", chat_id=owner, text=message,
               link_preview_options={"is_disabled": True},
               reply_markup=reply_markup, _journal_icon="statistics")


def _ack(store, owner, query, text):
    store.send("answerCallbackQuery", callback_query_id=query["id"], text=text,
               _journal_owner=owner)


def _edit_callback_message(store, owner, query, text):
    message = query.get("message") or {}
    mid = message.get("message_id")
    if type(mid) is not int:
        return
    if message.get("photo") or "caption" in message:
        store.send("editMessageCaption", chat_id=owner, message_id=mid, caption=text,
                   reply_markup={"inline_keyboard": []})
    else:
        store.send("editMessageText", chat_id=owner, message_id=mid, text=text,
                   link_preview_options={"is_disabled": True},
                   reply_markup={"inline_keyboard": []})


def _valid_callback(store, owner, query):
    message = query.get("message") or {}
    chat = message.get("chat") or {}
    sender = query.get("from") or {}
    return (
        owner is not None and store.get("owner") == owner
        and sender.get("id") == owner and sender.get("is_bot") is not True
        and chat.get("id") == owner and chat.get("type") == "private"
        and type(message.get("message_id")) is int and isinstance(query.get("id"), str)
    )


def handle_callback(store, owner, query):
    data = query.get("data", "") if isinstance(query, dict) else ""
    if not isinstance(data, str) or not data.startswith("sl:"):
        return False
    if not _valid_callback(store, owner, query):
        return True
    vault = getattr(store, "stories", None)
    if not vault:
        _ack(store, owner, query, "Story Insights временно недоступен.")
        return True
    match = re.fullmatch(r"sl:([0-9a-f]{12}):(connect|cancel|revoke)", data)
    if not match:
        _ack(store, owner, query, "Кнопка устарела. Отправьте /login ещё раз.")
        return True
    token, action = match.groups()
    if action == "revoke":
        status = vault.revoke_login(owner, token)
        if status == "revoking":
            _ack(store, owner, query, "Отзыв сеанса запущен.")
            _edit_callback_message(store, owner, query,
                                   "← Отзыв сеанса запущен. Проверьте «Устройства» в Telegram.")
        elif status == "expired":
            _ack(store, owner, query, "Сеанс уже завершён. Состояние — /stories.")
        else:
            _ack(store, owner, query, "Кнопка устарела. Откройте /stories ещё раз.")
        return True
    if action == "connect":
        status = vault.confirm_login(owner, token)
        if status == "started":
            _ack(store, owner, query, "Формирую официальный QR-код…")
            _edit_callback_message(store, owner, query,
                                   "⏳ Подключение подтверждено. Формирую официальный QR-код Telegram…")
        elif status == "qr_pending":
            _ack(store, owner, query, "QR-код уже сформирован. Проверьте сообщение с QR.")
            _edit_callback_message(store, owner, query,
                                   "QR-код уже сформирован. Проверьте сообщение с QR или отмените подключение.")
        elif status == "connected":
            _ack(store, owner, query, "Аккаунт уже подключён. Состояние — /stories.")
            _edit_callback_message(store, owner, query, "Аккаунт уже подключён. Состояние — /stories.")
        elif status == "space":
            _ack(store, owner, query, "Недостаточно места на сервере. Повторите позже.")
            _edit_callback_message(store, owner, query,
                                   "⚠️ Недостаточно места на сервере. Повторите /login позже.")
        elif status == "expired":
            _ack(store, owner, query, "Срок подтверждения истёк. Отправьте /login ещё раз.")
            _edit_callback_message(store, owner, query,
                                   "⚠️ Срок подтверждения истёк. Отправьте /login ещё раз.")
        else:
            _ack(store, owner, query, "Запрос устарел. Отправьте /login ещё раз.")
            _edit_callback_message(store, owner, query,
                                   "⚠️ Запрос устарел. Отправьте /login ещё раз.")
    else:
        status = vault.cancel_login(owner, token)
        if status == "cancelled":
            _ack(store, owner, query, "Подключение отменено.")
            _edit_callback_message(store, owner, query,
                                   "← Подключение отменено. Вы можете повторить попытку командой /login.")
        elif status == "expired":
            _ack(store, owner, query, "Запрос уже истёк.")
            _edit_callback_message(store, owner, query,
                                   "⚠️ Запрос уже истёк. Отправьте /login ещё раз.")
        elif status == "connected":
            _ack(store, owner, query, "Аккаунт уже подключён. Для отзыва используйте /stories_off.")
        elif status == "revoking":
            _ack(store, owner, query, "Отзыв сеанса уже выполняется.")
        else:
            _ack(store, owner, query, "Запрос устарел. Отправьте /login ещё раз.")
            _edit_callback_message(store, owner, query,
                                   "⚠️ Запрос устарел. Отправьте /login ещё раз.")
    return True


def handle(store, owner, msg):
    text = msg.get("text", "").strip()
    if text.startswith("/story_event"):
        return True
    if text not in ("/stories", "/login", "/login_2fa", "/stories_off"):
        return False
    if (msg.get("forward_origin") or msg.get("forward_date") or msg.get("via_bot")
            or msg.get("sender_chat") or msg.get("from", {}).get("is_bot")):
        return True
    vault = getattr(store, "stories", None)
    if not vault:
        store.say(owner, "Story Insights · мои истории\nВход временно недоступен. Архив и задачи работают независимо. "
                  "Для отзыва прежнего доступа завершите сеанс Journal Story Insights в Telegram → Устройства. "
                  "Не отправляйте пароли и коды в чат.")
        return True
    if text == "/stories_off":
        store.say(owner, vault.authorize(owner, revoke=True))
    elif text == "/login_2fa":
        store.say(owner, "Команда отключена. Ввод пароля Telegram в стороннем интерфейсе или на сервере не поддерживается. "
                         "Не отправляйте пароль в чат и не отключайте двухэтапную защиту.")
    elif text == "/login":
        ok, token, message = vault.offer_login(owner)
        if ok:
            _send_warning(store, owner, token, message)
        else:
            store.say(owner, message)
    else:
        state = vault.prune(owner) if hasattr(vault, "prune") else vault.get(owner)
        token = None
        if state:
            mode = {"personal": "Ожидается подтверждение входа.",
                    "confirm": "Ожидается подтверждение подключения.",
                    "qr": "Ожидается подтверждение QR.",
                    "revoke": "Идёт отзыв сеанса.",
                    "watch": "Наблюдение включено."}.get(state["mode"], "Состояние обновляется.")
            if state.get("last"):
                mode += " Последняя полная проверка — " + time.strftime("%d.%m %H:%M UTC", time.gmtime(state["last"]))
            if state.get("pending"):
                mode += " Обход продолжается. Обработано историй — " + str(state.get("processed", 0)) + "."
            if state.get("planned"):
                mode += " Пауза до следующего опроса — " + str(state["planned"]) + " с."
            if state.get("pause"):
                mode += " Часть списков неполная. Повтор автоматический."
            if state.get("mode") == "watch":
                offer = state.get("offer")
                if isinstance(offer, str) and re.fullmatch(r"[0-9a-f]{12}", offer):
                    token = offer
        else:
            mode = "Функция включена по умолчанию. Нет сеанса. Войти через Telegram — /login. Для QR нужен второй экран."
        params = dict(chat_id=owner, text=CONSENT + "\n" + mode,
                      link_preview_options={"is_disabled": True}, _journal_icon="statistics")
        if token:
            params["reply_markup"] = {"inline_keyboard": [[
                {"text": "← Отключить и отозвать", "callback_data": f"sl:{token}:revoke"},
            ]]}
        store.send("sendMessage", **params)
    return True
