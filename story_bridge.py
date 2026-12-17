"""Управление серверными сессиями. Только личный профиль Journal."""
import base64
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
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from story_legal import (
    CONSENT_SHA256,
    CONSENT_TEXT,
    CONSENT_TITLE,
    CONSENT_VERSION,
    FEATURE,
    POLICY_SHA256,
    POLICY_TEXT,
    POLICY_TITLE,
    POLICY_VERSION,
    document_chunks,
)

RESERVE = 512 * 1024**2
OFFER_SECONDS = 300
QR_SECONDS = 100
WARNING = "Поддерживаются только аккаунты Telegram без двухфакторной аутентификации."
LOGIN_PROMPT = (
    "Story Insights\n\n"
    "Отслеживание изменений просмотров ваших историй.\n\n"
    "Для подключения необходимо авторизовать аккаунт Telegram и предоставить согласие "
    "на обработку персональных данных.\n\n"
    "Отключить функцию можно в любое время: /stories_off."
)
CONSENT = "Story Insights\n\nОтслеживание изменений просмотров ваших историй."
TWO_FA_MESSAGE = (
    "Не удалось подключить Story Insights.\n\n"
    "Аккаунты с двухфакторной аутентификацией не поддерживаются. "
    "Настройки безопасности не изменены."
)
TWO_FA_NOTICE = TWO_FA_MESSAGE
OFF = "Story Insights отключён."
LEGACY_CONSENT_NOTICE = (
    "Обновлены условия Story Insights.\n\n"
    "Для продолжения работы ознакомьтесь с документами и подтвердите согласие."
)
STORY_NOTICE_EXPLANATION = (
    "Уведомление «Просмотр исчез» означает, что ранее доступная запись больше не отображается "
    "в списке просмотров."
)
CONSENT_STATUS_LABELS = {
    "not_given": "не предоставлено",
    "active": "предоставлено",
    "outdated": "требуется новое согласие",
    "revoked": "отозвано",
}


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
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS profiles(k BLOB PRIMARY KEY, due INTEGER, data BLOB);
            CREATE TABLE IF NOT EXISTS consents(k BLOB PRIMARY KEY, data BLOB NOT NULL);
        """)

    def index(self, owner):
        return hmac.digest(self.key, self.bot + b"/" + str(owner).encode(), "sha256")

    def consent_index(self, owner):
        return hmac.digest(self.key, b"consent/" + self.bot + b"/" + str(owner).encode(), "sha256")

    def _seal(self, key, data):
        nonce = os.urandom(12)
        plain = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()
        return nonce + AESGCM(self.key).encrypt(nonce, plain, key)

    def _open(self, key, blob):
        return json.loads(AESGCM(self.key).decrypt(blob[:12], blob[12:], key))

    def _put_consent(self, owner, record):
        key = self.consent_index(owner)
        blob = self._seal(key, record)
        with self.lock:
            self.db.execute("REPLACE INTO consents(k,data) VALUES (?,?)", (key, blob))

    def get_consent(self, owner):
        if type(owner) is not int or owner <= 0:
            return None
        key = self.consent_index(owner)
        with self.lock:
            row = self.db.execute("SELECT data FROM consents WHERE k=?", (key,)).fetchone()
        if not row:
            return None
        data = self._open(key, row[0])
        if data.get("user_id") != owner or data.get("feature") != FEATURE:
            raise ValueError("STORY_CONSENT")
        return data

    def has_valid_consent(self, owner):
        try:
            record = self.get_consent(owner)
        except Exception:
            return False
        return bool(
            record
            and record.get("consent_status") == "ACTIVE"
            and record.get("policy_version") == POLICY_VERSION
            and record.get("policy_sha256") == POLICY_SHA256
            and record.get("consent_version") == CONSENT_VERSION
            and record.get("consent_sha256") == CONSENT_SHA256
            and record.get("accepted_at")
            and not record.get("revoked_at")
        )

    def consent_state(self, owner):
        try:
            record = self.get_consent(owner)
        except Exception:
            return "outdated", None
        if not record:
            return "not_given", None
        if record.get("consent_status") == "REVOKED" or record.get("revoked_at"):
            return "revoked", record
        if self.has_valid_consent(owner):
            return "active", record
        return "outdated", record

    def record_consent(self, owner, method="button_accept", now=None):
        if type(owner) is not int or owner <= 0:
            raise ValueError("STORY_OWNER")
        stamp = int(time.time() if now is None else now)
        with self.lock:
            existing = self.get_consent(owner)
            same_versions = bool(
                existing
                and existing.get("policy_version") == POLICY_VERSION
                and existing.get("policy_sha256") == POLICY_SHA256
                and existing.get("consent_version") == CONSENT_VERSION
                and existing.get("consent_sha256") == CONSENT_SHA256
            )
            if existing and existing.get("consent_status") == "ACTIVE" and same_versions:
                return existing
            record = {
                "consent_id": existing["consent_id"] if existing and same_versions else secrets.token_hex(16),
                "user_id": owner,
                "feature": FEATURE,
                "policy_version": POLICY_VERSION,
                "policy_sha256": POLICY_SHA256,
                "consent_version": CONSENT_VERSION,
                "consent_sha256": CONSENT_SHA256,
                "accepted_at": stamp,
                "revoked_at": None,
                "consent_status": "ACTIVE",
                "acceptance_method": method if isinstance(method, str) and method else "button_accept",
                "created_at": existing.get("created_at", stamp) if existing else stamp,
                "updated_at": stamp,
            }
            with self.db:
                self._put_consent(owner, record)
            return record

    def revoke_consent(self, owner, now=None):
        stamp = int(time.time() if now is None else now)
        with self.lock:
            existing = self.get_consent(owner)
            if not existing:
                return None
            if existing.get("consent_status") == "REVOKED" and existing.get("revoked_at"):
                return existing
            record = dict(existing, consent_status="REVOKED", revoked_at=stamp, updated_at=stamp)
            with self.db:
                self._put_consent(owner, record)
            return record

    def subject_report(self, owner):
        """Отчёт для обработки обращения субъекта; не раскрывает сессию и содержимое снимков."""
        state = self.get(owner)
        record = self.get_consent(owner)
        return {
            "user_id": owner,
            "profile_present": bool(state),
            "profile_mode": state.get("mode") if state else None,
            "snapshots": len(state.get("snapshots") or {}) if state else 0,
            "consent_status": record.get("consent_status") if record else "NOT_GIVEN",
            "policy_version": record.get("policy_version") if record else None,
            "consent_version": record.get("consent_version") if record else None,
            "accepted_at": record.get("accepted_at") if record else None,
            "revoked_at": record.get("revoked_at") if record else None,
        }

    def erase_subject(self, owner):
        """Удаляет профиль и запись согласия по подтверждённому обращению субъекта."""
        report = self.subject_report(owner)
        removed_consent = False
        with self.lock:
            with self.db:
                row = self.db.execute("DELETE FROM consents WHERE k=?", (self.consent_index(owner),))
                removed_consent = row.rowcount > 0
        self.remove(owner)
        report.update(erased=True, consent_record_removed=removed_consent)
        return report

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
        """Показывает экран согласия и документы до формирования QR."""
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
                    if self.has_valid_consent(owner):
                        return False, None, "Story Insights уже подключён. Статус — /stories."
                    token = secrets.token_hex(6)
                    self.put(dict(state, offer=token), OFFER_SECONDS + 1)
                    return True, token, LOGIN_PROMPT
                if mode == "revoke":
                    return False, None, "Отключение уже выполняется."
                return False, None, "QR-код уже сформирован. Проверьте сообщение с QR."
            if shutil.disk_usage(self.root).free < RESERVE:
                return False, None, "Недостаточно места на сервере. Повторите позже."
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
            if not self.has_valid_consent(owner):
                return "consent_required"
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
            self.revoke_consent(owner)
            self.put(dict(owner=owner, epoch=secrets.token_hex(16), mode="revoke",
                          session=state["session"]))
            return "revoking"

    def authorize(self, owner, revoke=False, personal=False):
        with self.lock:
            state = self.get(owner)
            if revoke:
                self.revoke_consent(owner)
                if state and state.get("session"):
                    self.put(dict(owner=owner, epoch=secrets.token_hex(16), mode="revoke",
                                  session=state["session"]))
                    return "Отключаю Story Insights…"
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


def _local_stamp(store, owner, stamp):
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
        tz = ZoneInfo(zone)
    except (TypeError, ZoneInfoNotFoundError, ValueError):
        tz = ZoneInfo("Europe/Moscow")
    from datetime import datetime
    return datetime.fromtimestamp(stamp, tz).strftime("%d.%m.%Y, %H:%M")


def _send_login_screen(store, owner, token, message):
    reply_markup = {"inline_keyboard": [
        [{"text": "Политика конфиденциальности", "callback_data": f"sl:{token}:policy"}],
        [{"text": "Согласие на обработку данных", "callback_data": f"sl:{token}:consent_doc"}],
        [{"text": "Даю согласие", "callback_data": f"sl:{token}:connect"},
         {"text": "Отмена", "callback_data": f"sl:{token}:cancel"}],
    ]}
    store.send("sendMessage", chat_id=owner, text=message,
               link_preview_options={"is_disabled": True},
               reply_markup=reply_markup, _journal_icon="statistics")


def _send_warning(store, owner, token, message):
    return _send_login_screen(store, owner, token, message)


def _send_document(store, owner, text, filename, caption):
    store.send("sendDocument", chat_id=owner, caption=caption,
               _journal_document={
                   "filename": filename,
                   "content": base64.b64encode(text.encode("utf-8")).decode("ascii"),
               })


def _send_policy(store, owner):
    _send_document(store, owner, POLICY_TEXT,
                   f"story-insights-privacy-policy-v{POLICY_VERSION}.md",
                   POLICY_TITLE + " · версия " + POLICY_VERSION)


def _send_consent_document(store, owner):
    _send_document(store, owner, CONSENT_TEXT,
                   f"story-insights-consent-v{CONSENT_VERSION}.md",
                   CONSENT_TITLE + " · версия " + CONSENT_VERSION)


def _send_consent_status(store, owner, vault):
    state_label, record = vault.consent_state(owner) if vault else ("not_given", None)
    label = CONSENT_STATUS_LABELS.get(state_label, state_label)
    lines = [CONSENT_TITLE, "", "Статус: " + label,
             "Версия согласия: " + CONSENT_VERSION,
             "Версия политики: " + POLICY_VERSION]
    if record:
        if record.get("accepted_at"):
            lines.append("Принято: " + _local_stamp(store, owner, record["accepted_at"]))
        if record.get("revoked_at"):
            lines.append("Отозвано: " + _local_stamp(store, owner, record["revoked_at"]))
    store.send("sendMessage", chat_id=owner, text="\n".join(lines),
               link_preview_options={"is_disabled": True}, _journal_icon="statistics")


def _require_consent_screen(store, owner, token):
    reply_markup = {"inline_keyboard": [
        [{"text": "Документы", "callback_data": f"sl:{token}:docs"}],
        [{"text": "Даю согласие", "callback_data": f"sl:{token}:connect"}],
        [{"text": "Отключить Story Insights", "callback_data": f"sl:{token}:revoke"}],
    ]}
    store.send("sendMessage", chat_id=owner,
               text="Story Insights\n\nСтатус: требуется согласие\n\n"
                    "Ознакомьтесь с документами и подтвердите согласие, чтобы продолжить.",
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
    if not isinstance(query, dict):
        return False
    message = query.get("message") if isinstance(query.get("message"), dict) else {}
    chat = message.get("chat") if isinstance(message.get("chat"), dict) else {}
    sender = query.get("from") if isinstance(query.get("from"), dict) else {}
    origin = message.get("from")
    if origin is not None and not isinstance(origin, dict):
        return False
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
    match = re.fullmatch(r"sl:([0-9a-f]{12}):(connect|accept|cancel|revoke|policy|consent_doc|docs)", data)
    if not match:
        _ack(store, owner, query, "Кнопка устарела. Отправьте /login ещё раз.")
        return True
    token, action = match.groups()
    if action == "policy":
        _ack(store, owner, query, "Политика отправлена файлом.")
        _send_policy(store, owner)
        return True
    if action == "consent_doc":
        _ack(store, owner, query, "Согласие отправлено файлом.")
        _send_consent_document(store, owner)
        return True
    if action == "docs":
        _ack(store, owner, query, "Документы отправлены файлами.")
        _send_policy(store, owner)
        _send_consent_document(store, owner)
        return True
    vault = getattr(store, "stories", None)
    if not vault:
        _ack(store, owner, query, "Story Insights временно недоступен.")
        return True
    if action == "revoke":
        status = vault.revoke_login(owner, token)
        if status == "revoking":
            _ack(store, owner, query, "Отключение запущено.")
            _edit_callback_message(store, owner, query, "Отключаю Story Insights…")
        elif status == "expired":
            _ack(store, owner, query, "Story Insights уже отключён.")
        else:
            _ack(store, owner, query, "Кнопка устарела. Откройте /stories.")
        return True
    if action in ("connect", "accept"):
        status = None
        now = time.time()
        with vault.lock:
            state = vault.get(owner)
            if not state:
                status = "expired"
            elif state.get("mode") == "confirm":
                if state.get("until", 0) <= now:
                    vault.remove(owner)
                    status = "expired"
                elif not state.get("offer") or not hmac.compare_digest(str(state["offer"]), str(token)):
                    status = "stale"
                else:
                    vault.record_consent(owner, "button_accept")
                    status = vault.confirm_login(owner, token)
            elif state.get("mode") == "watch":
                if not state.get("offer") or not hmac.compare_digest(str(state["offer"]), str(token)):
                    status = "stale"
                else:
                    vault.record_consent(owner, "button_accept")
                    current = vault.get(owner)
                    vault.put(current, 0)
                    status = "connected_consent"
            elif state.get("mode") == "qr":
                status = "qr_pending" if state.get("offer") and hmac.compare_digest(str(state["offer"]), str(token)) else "stale"
            elif state.get("mode") == "revoke":
                status = "revoking"
            else:
                status = "stale"
        if status == "started":
            _ack(store, owner, query, "Согласие принято. Формирую QR-код…")
            _edit_callback_message(store, owner, query,
                                   "Согласие принято. Формирую официальный QR-код Telegram…")
        elif status == "connected_consent":
            _ack(store, owner, query, "Согласие принято.")
            _edit_callback_message(store, owner, query,
                                   "Согласие принято. Story Insights продолжает работу.")
        elif status == "qr_pending":
            _ack(store, owner, query, "QR-код уже сформирован.")
            _edit_callback_message(store, owner, query,
                                   "QR-код уже сформирован. Проверьте сообщение с QR.")
        elif status == "connected":
            _ack(store, owner, query, "Story Insights уже подключён.")
            _edit_callback_message(store, owner, query, "Story Insights уже подключён.")
        elif status == "revoking":
            _ack(store, owner, query, "Отключение уже выполняется.")
        elif status == "space":
            _ack(store, owner, query, "Недостаточно места на сервере. Повторите позже.")
            _edit_callback_message(store, owner, query,
                                   "Недостаточно места на сервере. Повторите позже.")
        elif status == "expired":
            _ack(store, owner, query, "Срок подтверждения истёк. Отправьте /login ещё раз.")
            _edit_callback_message(store, owner, query,
                                   "Срок подтверждения истёк. Отправьте /login ещё раз.")
        elif status == "consent_required":
            _ack(store, owner, query, "Нужно принять согласие. Отправьте /login ещё раз.")
            _edit_callback_message(store, owner, query,
                                   "Нужно принять согласие. Отправьте /login ещё раз.")
        else:
            _ack(store, owner, query, "Запрос устарел. Отправьте /login ещё раз.")
            _edit_callback_message(store, owner, query,
                                   "Запрос устарел. Отправьте /login ещё раз.")
        return True
    status = vault.cancel_login(owner, token)
    if status == "cancelled":
        _ack(store, owner, query, "Подключение отменено.")
        _edit_callback_message(store, owner, query, "Подключение отменено.")
    elif status == "expired":
        _ack(store, owner, query, "Запрос уже истёк.")
        _edit_callback_message(store, owner, query,
                               "Запрос истёк. Отправьте /login ещё раз.")
    elif status == "connected":
        _ack(store, owner, query, "Story Insights уже подключён.")
    elif status == "revoking":
        _ack(store, owner, query, "Отключение уже выполняется.")
    else:
        _ack(store, owner, query, "Запрос устарел. Отправьте /login ещё раз.")
        _edit_callback_message(store, owner, query,
                               "Запрос устарел. Отправьте /login ещё раз.")
    return True


def handle(store, owner, msg):
    if not isinstance(msg, dict):
        return False
    raw_text = msg.get("text")
    text = raw_text.strip() if isinstance(raw_text, str) else ""
    if text.startswith("/story_event"):
        return True
    if text not in ("/stories", "/login", "/login_2fa", "/stories_off", "/privacy", "/consent"):
        return False
    sender = msg.get("from") if isinstance(msg.get("from"), dict) else {}
    if (msg.get("forward_origin") or msg.get("forward_date") or msg.get("via_bot")
            or msg.get("sender_chat") or sender.get("is_bot")):
        return True
    if text == "/privacy":
        _send_policy(store, owner)
        return True
    if text == "/consent":
        vault = getattr(store, "stories", None)
        _send_consent_status(store, owner, vault)
        _send_consent_document(store, owner)
        return True
    vault = getattr(store, "stories", None)
    if not vault:
        store.say(owner, "Story Insights временно недоступен. Документы — /privacy и /consent. "
                  "Для отзыва прежнего доступа завершите сеанс Journal Story Insights в Telegram → Устройства.")
        return True
    if text == "/stories_off":
        store.say(owner, vault.authorize(owner, revoke=True))
    elif text == "/login_2fa":
        store.say(owner, "Команда отключена. Ввод пароля Telegram в стороннем интерфейсе или на сервере не поддерживается. "
                         "Не отправляйте пароль в чат и не отключайте двухэтапную защиту.")
    elif text == "/login":
        ok, token, message = vault.offer_login(owner)
        if ok:
            _send_login_screen(store, owner, token, message)
        else:
            store.say(owner, message)
    else:
        state = vault.prune(owner) if hasattr(vault, "prune") else vault.get(owner)
        token = None
        if state:
            mode = state["mode"]
            if mode == "watch" and not vault.has_valid_consent(owner):
                offer = state.get("offer")
                if not (isinstance(offer, str) and re.fullmatch(r"[0-9a-f]{12}", offer)):
                    offer = secrets.token_hex(6)
                    vault.put(dict(state, offer=offer), OFFER_SECONDS + 1)
                _require_consent_screen(store, owner, offer)
                return True
            if mode == "watch":
                status_text = "Story Insights\n\nСтатус: подключён"
                if state.get("last"):
                    status_text += "\nПоследняя полная проверка: " + _local_stamp(store, owner, state["last"])
                if state.get("planned") is not None:
                    try:
                        seconds = int(state["planned"])
                    except (TypeError, ValueError):
                        seconds = 0
                    status_text += ("\nСледующая проверка: через " + str(seconds) + " с"
                                    if seconds > 0 else "\nСледующая проверка: выполняется")
                status_text += ("\n\n" + STORY_NOTICE_EXPLANATION +
                                "\n\nОтключение — /stories_off. Документы — /privacy и /consent.")
                offer = state.get("offer")
                if isinstance(offer, str) and re.fullmatch(r"[0-9a-f]{12}", offer):
                    token = offer
            elif mode == "confirm":
                status_text = "Story Insights\n\nСтатус: ожидает согласия\n\nОтправьте /login, чтобы открыть документы и подтвердить согласие."
            elif mode == "qr":
                status_text = "Story Insights\n\nСтатус: ожидает подтверждения QR-кода."
            elif mode == "revoke":
                status_text = "Story Insights\n\nСтатус: отключение выполняется."
            elif mode == "personal":
                status_text = "Story Insights\n\nСтатус: ожидает подтверждения входа."
            else:
                status_text = "Story Insights\n\nСтатус: обновляется."
        else:
            status_text = ("Story Insights\n\nСтатус: не подключён\n"
                           "Подключение — /login. Документы — /privacy и /consent.")
        params = dict(chat_id=owner, text=status_text,
                      link_preview_options={"is_disabled": True}, _journal_icon="statistics")
        if token:
            params["reply_markup"] = {"inline_keyboard": [[
                {"text": "Отключить Story Insights", "callback_data": f"sl:{token}:revoke"},
            ]]}
        store.send("sendMessage", **params)
    return True
