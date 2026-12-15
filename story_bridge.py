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
CONSENT = ("Story Insights · мои истории\n"
           "Journal создаст на сервере пользовательский сеанс Telegram с широкими правами. "
           "Он будет проверять доступные просмотры ваших активных, профильных, закреплённых и архивных историй и присылать уведомления "
           "об исчезновении ранее видимых записей. Скрытые изначально просмотры недоступны. "
           "Ключ сеанса и данные сравнения хранятся на сервере в зашифрованном виде. "
           "Уведомления остаются в Telegram. Для отзыва — /stories_off и Настройки → Устройства.\n"
           "Если включена двухэтапная проверка, подтверждение откроется на защищённой странице Journal: "
           "пароль вводится только в вашем браузере и не отправляется боту. "
           "Не отправляйте коды, пароли или ключи в чат.")
OFF = ("Наблюдение остановлено. Проверьте Настройки → Устройства в Telegram. "
       "Если остался сеанс Journal Story Insights, завершите его там.")
TOKEN_RE = re.compile(r"[A-Za-z0-9_-]{43}")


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
        return hmac.digest(self.key, self.bot+b"/"+str(owner).encode(), "sha256")

    def decrypt(self, k, raw):
        data = json.loads(AESGCM(self.key).decrypt(raw[:12], raw[12:], k))
        if self.index(data['owner']) != k:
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
        if len(plain) > 1024*1024:
            raise ValueError("STORY_BUDGET")
        blob = nonce + AESGCM(self.key).encrypt(nonce, plain, k)
        with self.lock, self.db:
            self.db.execute("REPLACE INTO profiles VALUES (?,?,?)", (k, int(time.time())+delay, blob))

    def remove(self, owner):
        with self.lock, self.db:
            self.db.execute("DELETE FROM profiles WHERE k=?", (self.index(owner),))

    def token_hash(self, token):
        if not isinstance(token, str) or not TOKEN_RE.fullmatch(token):
            raise ValueError("STORY_TOKEN")
        return hmac.new(self.key, b"story-auth-2fa\0" + token.encode("ascii"), "sha256").hexdigest()

    def find_token(self, token_hash):
        if not isinstance(token_hash, str) or not re.fullmatch("[0-9a-f]{64}", token_hash):
            return None
        with self.lock:
            rows = self.db.execute("SELECT k,data FROM profiles").fetchall()
            for k, blob in rows:
                try:
                    data = self.decrypt(k, blob)
                except Exception:
                    continue
                if data.get("mode") == "2fa" and hmac.compare_digest(str(data.get("token_hash", "")), token_hash):
                    return data
        return None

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

    def commit_new_epoch(self, data, delay=0):
        with self.lock:
            current = self.get(data["owner"])
            if not current or current["epoch"] != data["epoch"]:
                return None
            updated = dict(data, epoch=secrets.token_hex(16))
            self.put(updated, delay)
            return updated

    def due(self, busy, capacity):
        with self.lock:
            rows = self.db.execute("SELECT k,data FROM profiles WHERE due<=? ORDER BY due,k LIMIT ?",
                                   (int(time.time()), capacity+len(busy))).fetchall()
            result = []
            for k, blob in rows:
                if k in busy:
                    continue
                try:
                    result.append(self.decrypt(k, blob))
                except Exception:
                    with self.db:
                        self.db.execute("UPDATE profiles SET due=? WHERE k=?", (int(time.time())+300,k))
                    continue
                if len(result) >= capacity:
                    break
            return result

    def authorize(self, owner, revoke=False, personal=False):
        with self.lock:
            state = self.get(owner)
            if revoke:
                if state and state.get("session"):
                    self.put(dict(owner=owner, epoch=secrets.token_hex(16), mode="revoke",
                                  session=state["session"], auth_msg=state.get("auth_msg")))
                else:
                    self.remove(owner)
                return OFF
            if state and state.get("mode")=="personal" and state["until"]<=time.time():
                self.remove(owner)
                state=None
            if state:
                return "Уже есть запрос или сеанс. Состояние — /stories."
            if shutil.disk_usage(self.root).free < RESERVE:
                return "Временно недоступно: недостаточно места на сервере. Повторите позже."
            if personal:
                self.put(dict(owner=owner,epoch=secrets.token_hex(16),mode="personal",until=time.time()+300),301)
                return "Ожидается подтверждение входа."
            self.put(dict(owner=owner, epoch=secrets.token_hex(16), mode="qr", until=time.time()+100))
            return "Запрошен QR. Сканируйте только свой код через Telegram → Устройства. Не пересылайте его."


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
        store.say(owner, "Команда больше не нужна. Используйте /login: вход с двухэтапной проверкой "
                         "подтверждается в защищённом окне, пароль в чат не отправляйте.")
    elif text == "/login":
        store.say(owner, CONSENT + "\n" + vault.authorize(owner))
    else:
        state = vault.get(owner)
        if state:
            mode = {"personal":"Ожидается подтверждение входа.", "qr":"Ожидается подтверждение QR.",
                    "2fa":"Ожидается подтверждение 2FA на защищённой странице.",
                    "revoke":"Идёт отзыв сеанса.", "watch":"Наблюдение включено."}.get(state["mode"], "Состояние обновляется.")
            if state.get("mode") == "2fa" and state.get("until", 0) > time.time():
                mode += " Ссылка действует ещё " + str(max(1, int((state["until"] - time.time()) // 60) + 1)) + " мин."
            if state.get("last"):
                mode += " Последняя полная проверка — " + time.strftime("%d.%m %H:%M UTC", time.gmtime(state["last"]))
            if state.get("pending"):
                mode += " Обход продолжается. Обработано историй — " + str(state.get("processed",0)) + "."
            if state.get("planned"):
                mode += " Пауза до следующего опроса — " + str(state["planned"]) + " с."
            if state.get("pause"):
                mode += " Часть списков неполная. Повтор автоматический."
        else:
            mode = "Функция включена по умолчанию. Нет сеанса. Войти через Telegram — /login. Для QR нужен второй экран."
        store.say(owner, CONSENT + "\n" + mode)
    return True
