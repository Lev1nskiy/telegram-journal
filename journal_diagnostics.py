"""Metadata-only diagnostics for a single explicitly configured test chat."""
import json
import re
import sqlite3
import time
from datetime import datetime, timezone

EVENTS = ("business_message", "edited_business_message", "deleted_business_messages")
FIELDS = (
    "business_connection_id", "chat", "from", "message_id", "message_ids",
    "date", "edit_date", "reply_to_message", "external_reply", "quote", "text",
    "caption", "photo", "video", "video_note", "has_protected_content",
    "message_auto_delete_timer_changed", "ttl_seconds", "ephemeral_message_id",
)
MEDIA = ("photo", "video", "video_note")
SESSION_SECONDS = 30 * 60
SESSION_ROWS = 300


def mapping(value):
    return value if isinstance(value, dict) else {}


def integer(value):
    return value if type(value) is int else None


def shape(message):
    message = mapping(message)
    result = {
        "object": bool(message),
        "fields": [field for field in FIELDS if field in message],
    }
    if "message_id" in message:
        result["message_id"] = integer(message["message_id"])
    if "has_protected_content" in message:
        value = message["has_protected_content"]
        result["protected"] = value if isinstance(value, bool) else None
    for field in MEDIA:
        if field not in message:
            continue
        raw = message[field]
        entries = raw if field == "photo" and isinstance(raw, list) else [raw]
        result[field] = {
            key: any(isinstance(mapping(entry).get(key), str) and bool(entry[key])
                     for entry in entries)
            for key in ("file_id", "file_unique_id")
        }
    return result


class Diagnostics:
    def __init__(self, test_chat, emit=None):
        self.test_chat = test_chat
        self.emit = emit if emit is not None else self.console
        self.until = 0
        self.written = 0
        self.failed = 0
        self.last_update = None

    @staticmethod
    def console(line):
        print("[journal-debug] " + line, flush=True)

    @classmethod
    def from_file(cls, path):
        try:
            # A truncated or oversized configuration is treated as invalid.
            with path.open(encoding="ascii") as stream:
                value = stream.read(128).strip()
        except FileNotFoundError:
            return cls(None)
        except (OSError, UnicodeError):
            return cls(None)
        return cls(int(value) if re.fullmatch(r"[1-9][0-9]{0,15}", value) else None)

    def active(self):
        return self.written < SESSION_ROWS and time.monotonic() < self.until

    def command(self, text):
        """Called only after the existing owner and private-chat checks."""
        if text == "/debug_on":
            if self.test_chat is None:
                return "Диагностика выключена. Задай ID тестового чата в .journal-debug-chat и перезапусти."
            self.until = time.monotonic() + SESSION_SECONDS
            self.written = self.failed = 0
            self.last_update = None
            return f"Диагностика включена для тестового чата {self.test_chat} на 30 минут или 300 записей."
        if text == "/debug_off":
            self.until = 0
            return "Диагностика выключена."
        if text == "/debug_status":
            mode = "включена" if self.active() else "выключена"
            chat = self.test_chat if self.test_chat is not None else "не задан"
            return f"Диагностика {mode}. Тестовый чат: {chat}. Записей: {self.written}. Ошибок: {self.failed}."
        return None

    def observe(self, store, update, received_at):
        """Run after the main transaction. A logging failure cannot undo it."""
        if not self.active():
            return
        try:
            self.record(store, update, received_at)
        except (OSError, sqlite3.Error, ValueError):
            self.failed += 1
            self.until = 0

    def record(self, store, update, received_at):
        event = next((name for name in EVENTS if name in update), None)
        if event is None:
            return
        msg = mapping(update[event])
        chat = mapping(msg.get("chat"))
        conn = msg.get("business_connection_id")
        if chat.get("type") != "private" or integer(chat.get("id")) != self.test_chat:
            return
        if not isinstance(conn, str) or store.get("conn", conn) is not True:
            return
        update_id = integer(update.get("update_id"))
        if update_id is not None and self.last_update is not None and update_id <= self.last_update:
            return
        result = {
            "received_at_utc": datetime.fromtimestamp(received_at, timezone.utc).isoformat(timespec="milliseconds"),
            "event": event,
            "update_id": update_id,
            "message": shape(msg),
        }
        if event == "deleted_business_messages":
            ids = msg.get("message_ids")
            if isinstance(ids, list):
                result["message_ids"] = [value for value in ids if integer(value) is not None]
        for field in ("reply_to_message", "external_reply"):
            if field in msg:
                result[field] = shape(msg[field])
        self.emit(json.dumps(result, separators=(",", ":")))
        self.last_update = update_id
        self.written += 1
