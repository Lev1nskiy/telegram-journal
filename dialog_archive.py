"""Encrypted, retention-scoped archive within the journal's SQLite transaction."""
import csv
import hashlib
import io
import json
import re
import secrets
import shutil
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from zipfile import ZIP_DEFLATED, ZipFile

from cryptography.fernet import InvalidToken

from archive_media import MAX_FILE, failure
from journal_access import NativeAccess

DAY = 86400
MAX_MEDIA = 128 * 1024 * 1024
MAX_VERSIONS = 50_000
MAX_MESSAGES = 60_000
WARN_THRESHOLD = 0.90
MAX_EXPORT = 16 * 1024 * 1024
PAGE = 50


def _near_limit(limit):
    return max(1, (limit * 9 + 9) // 10)

SKIP_REASONS = {
    "ambiguous_same_second": "неоднозначная граница согласия в ту же секунду",
    "ambiguous_same_second_connection": "неоднозначный порядок сообщений при смене подключения",
    "version_limit": "достигнут лимит версий",
    "message_limit": "достигнут лимит записей",
    "message_limit_delete": "достигнут лимит записей при удалении",
}


def _bump_skip_stats(stats, reason, now):
    stamp = int(now)
    stats = dict(stats or {})
    by_reason = dict(stats.get("by_reason") or {})
    by_reason[reason] = by_reason.get(reason, 0) + 1
    stats["total_skips"] = stats.get("total_skips", 0) + 1
    stats["by_reason"] = by_reason
    if stats.get("first_skip_at") is None:
        stats["first_skip_at"] = stamp
    stats["last_skip_at"] = stamp
    stats["last_reason"] = reason
    return stats


MEDIA_STATUS = {"file_unavailable": "Telegram не предоставил доступный файл.",
    "file_too_large": "Файл превышает лимит архивирования.",
    "telegram_size_limit": "Облачный Telegram Bot API не скачивает файлы больше 20 МБ. Копии нет.",
    "quota": "Недостаточно места в квоте архива для зашифрованной копии.",
    "disk_reserve": "Копия не создана, чтобы сохранить резерв свободного места на сервере.",
    "incomplete_file": "Размер полученного файла не совпал с ожидаемым. Неполная копия не сохранена.",
    "global_quota": "Недостаточно общей квоты или свободного места для загрузки.",
    "download_failed": "Файл не удалось загрузить после повторных попыток.",
    "telegram_rate_limit": "Telegram ограничил частоту запросов.",
    "pending": "Архивная копия вложения ещё не подтверждена."}


def is_ephemeral(message):
    return bool(message.get("ephemeral_message_id") or message.get("ttl_seconds")
                or message.get("is_ephemeral") or message.get("self_destruct_type"))


def media_info(message, media_types):
    for field in media_types:
        if field in message:
            value = message[field]
            if field == "photo":
                images = [entry for entry in value if isinstance(entry, dict)] if isinstance(value, list) else []
                value = max(images, key=lambda p: (bool(p.get("file_id")), p.get("file_size") or 0,
                                                 (p.get("width") or 0) * (p.get("height") or 0)), default={})
            return field, value if isinstance(value, dict) else {}
    return "text" if "text" in message else None, {}


class DialogArchive:
    def __init__(self, store, media_types, notify, fmt_time, disk_folder=None):
        self.store = store
        self.db = store.db
        self.media_types = media_types
        self.notify = notify
        self.fmt_time = fmt_time
        self.disk_folder = disk_folder
        self.worker = None
        self.future = None
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS ja_messages (
              id INTEGER PRIMARY KEY AUTOINCREMENT, scope BLOB NOT NULL, identity BLOB NOT NULL UNIQUE,
              sent_sort INTEGER NOT NULL, retain_until INTEGER NOT NULL, observation BLOB NOT NULL,
              latest INTEGER, latest_at INTEGER NOT NULL DEFAULT 0, deleted INTEGER NOT NULL DEFAULT 0);
            CREATE INDEX IF NOT EXISTS ja_messages_scope_time ON ja_messages(scope,sent_sort,id);
            CREATE INDEX IF NOT EXISTS ja_messages_expiry ON ja_messages(retain_until);
            CREATE TABLE IF NOT EXISTS ja_versions (
              id INTEGER PRIMARY KEY AUTOINCREMENT, msg INTEGER NOT NULL, revision BLOB NOT NULL,
              data BLOB NOT NULL, availability TEXT NOT NULL, media BLOB, digest BLOB, suffix TEXT,
              attempts INTEGER NOT NULL DEFAULT 0, due INTEGER NOT NULL DEFAULT 0,
              UNIQUE(msg,revision));
            CREATE INDEX IF NOT EXISTS ja_versions_jobs ON ja_versions(availability,due,id);
            CREATE TABLE IF NOT EXISTS ja_queue (
              id INTEGER PRIMARY KEY, scope BLOB NOT NULL, deadline INTEGER NOT NULL,
              version INTEGER, export_page INTEGER);
            CREATE INDEX IF NOT EXISTS ja_queue_scope ON ja_queue(scope);
            CREATE TABLE IF NOT EXISTS ja_cache (
              key BLOB PRIMARY KEY, scope BLOB NOT NULL);
            CREATE INDEX IF NOT EXISTS ja_cache_scope ON ja_cache(scope);
            CREATE TRIGGER IF NOT EXISTS ja_cache_remove AFTER DELETE ON state
              BEGIN DELETE FROM ja_cache WHERE key=OLD.k; END;
            CREATE TRIGGER IF NOT EXISTS ja_queue_remove AFTER DELETE ON queue
              BEGIN DELETE FROM ja_queue WHERE id=OLD.id; END;
            CREATE TRIGGER IF NOT EXISTS ja_messages_remove AFTER DELETE ON ja_messages
              BEGIN DELETE FROM ja_versions WHERE msg=OLD.id; END;
        """)
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            if not self.store.get("ja_queue_scope_v1"):
                # Old personal notifications identify only the recipient, not the source dialog.
                self.db.execute("DELETE FROM queue WHERE NOT EXISTS (SELECT 1 FROM ja_queue WHERE id=queue.id)")
                self.store.put(True, "ja_queue_scope_v1")
        store.archive = self
        self.access = NativeAccess(store)

    def scope(self, owner, chat):
        return self.store.index(("ja", owner, chat))

    def policy(self, owner, chat):
        return self.store.get("ja_policy", owner, chat) or {}

    def command(self, owner, text):
        parts = text.split()
        if parts and parts[0] in ('/dialogs', '/archive_privacy', '/archive_delete'):
            if self.store.get('owner') != owner:
                return True
            if parts[0] == '/archive_privacy' and len(parts) == 1:
                self.store.say(owner, 'Journal сохраняет доступные новые сообщения, версии и вложения из диалогов Telegram, '
                               'включая удалённые, обычно до 30 дней. Доступ к чатам меняется в настройках Telegram. '
                               'Удалить сохранённое — /archive_delete ID_чата. Одноразовое и защищённое содержимое не копируется. '
                               'Обычные голосовые доступного диалога обрабатываются через Groq без истории и Telegram ID, '
                               'когда действует подтверждение условий обработки данных и ZDR; иначе голосовые временно не распознаются. '
                               '/voice_status — состояние; ограничить обработку — убрать доступ бота к чату или /archive_delete ID_чата.')
            elif parts[0] == '/archive_delete' and len(parts) == 2 and re.fullmatch(r'[1-9][0-9]{0,15}', parts[1]):
                self.revoke(owner, int(parts[1]))
            elif parts[0] == '/dialogs' and len(parts) == 1:
                # Bounded list, no attempt to enumerate Telegram's unseen chats.
                rows = self.access.dialogs()
                lines = []
                for data in rows[:30]:
                    policy = self.policy(owner, data['chat'])
                    status = 'доступ активен' if self.access.allowed(owner, data['chat']) else 'обработка остановлена'
                    lines.append(f"{data['chat']} · {status} · {policy.get('days', '—')} дн.")
                self.store.say(owner, 'Обнаруженные диалоги:\n' + ('\n'.join(lines) or 'Пока нет событий.')
                               + ('\nПоказаны последние 30.' if len(rows) > 30 else ''))
            else:
                self.store.say(owner, 'Команды: /dialogs, /privacy, /archive_delete ID_чата.')
            return True
        if not parts or parts[0] not in ("/archive_offer", "/archive_status", "/archive_off",
                                         "/archive_export", "/archive_export_csv", "/archive_file"):
            return False
        cmd = parts[0]
        if len(parts) == 1 and cmd in ("/archive_export", "/archive_export_csv") and getattr(self.store.search,"deep",False):
            self.store.search.open_picker(owner,target=cmd[1:])
            return True
        arity = len(parts) in ((3,) if cmd in ("/archive_offer", "/archive_file")
                              else (2, 3) if cmd in ("/archive_export", "/archive_export_csv") else (2,))
        digits = all(re.fullmatch(r"[1-9][0-9]{0,15}", part) for part in parts[1:])
        if not arity or not digits:
            self.store.say(owner, "Команды: /archive_offer ID_чата дни (1–365), /archive_status ID_чата, "
                           "/archive_off ID_чата, /archive_export ID_чата [номер_страницы], "
                           "/archive_export_csv ID_чата [номер_страницы], "
                           "/archive_file ID_чата номер_версии.")
            return True
        chat = int(parts[1])
        if cmd == "/archive_offer":
            days = int(parts[2])
            if not 1 <= days <= 365 or chat == owner:
                self.store.say(owner, "Укажи ID собеседника и срок хранения от 1 до 365 дней.")
                return True
            code = secrets.token_urlsafe(18)
            deadline = int(time.time()) + DAY
            self.store.put({"code": code, "days": days}, "ja_offer", owner, chat,
                           expires_at=deadline)
            boundary = self.queue_boundary()
            self.store.say(owner, f"Сообщи собеседнику, что архив включает обычные сообщения, версии и "
                           f"вложения обеих сторон, даже после удаления, до {days} дн. "
                           "Попроси его отправить в этом личном чате:\n"
                           f"/archive_consent {code}\n"
                           "Подтверждение действует 24 часа. Собеседник может отозвать согласие в этом же чате: "
                           "/archive_revoke. Архив доступен владельцу бота.")
            self.tag(boundary, self.scope(owner, chat), deadline)
        elif cmd == "/archive_off":
            self.revoke(owner, chat)
        elif cmd == "/archive_status":
            info = self.status_state(owner, chat)
            state = info["policy"]
            media_status = ""
            if self.store.get("owner") == owner and info["archive_accessible"]:
                counts = self.db.execute("""SELECT v.availability, COUNT(*) FROM ja_messages m
                    JOIN ja_versions v ON v.id=m.latest WHERE m.scope=? AND m.retain_until>?
                    AND v.availability NOT IN ('text_only','restricted') GROUP BY v.availability""",
                    (self.scope(owner, chat), int(time.time())))
                for reason, count in counts:
                    description = "Копия сохранена." if reason == "stored" else MEDIA_STATUS.get(reason)
                    if description:
                        media_status += f"\n{description} Количество — {count}."
            if info["policy_state"] == "active":
                headline = f"Архив чата {chat}: активен, срок {state['days']} дн."
            elif info["policy_state"] == "revoked":
                headline = f"Архив чата {chat}: отозван и выключен."
            else:
                headline = f"Архив чата {chat}: не настроен (выключен)."

            conn_labels = {"connected": "активно", "disconnected": "отключено", "unknown": "неизвестно"}
            rec = info["recording_state"]
            if rec == "recording":
                rec_line = "\nЗапись: активна. Архив доступен."
            elif rec == "paused_disconnected":
                rec_line = ("\nПодключение Telegram недоступно. Запись приостановлена: подключение отключено. "
                            "Следующий шаг: включите бота в Telegram Business и откройте /connect.")
            elif rec == "paused_unknown_connection":
                rec_line = ("\nСостояние подключения неизвестно. Запись приостановлена "
                            "до подтверждения подключения (/connect).")
            elif rec == "paused_connection_change":
                access_note = ("Прежний архив доступен по действующим правилам." if info["archive_accessible"]
                               else "Прежний архив недоступен.")
                rec_line = ("\nЗапись приостановлена. Для нового подключения требуется подтверждение подключения "
                            "или новое согласие (/archive_offer).\n" + access_note)
            elif rec == "paused_storage_limit":
                access_note = ("Прежний архив доступен по действующим правилам." if info["archive_accessible"]
                               else "Прежний архив недоступен.")
                rec_line = "\nЗапись приостановлена: достигнут лимит хранилища.\n" + access_note
            elif rec == "stopped_revoked":
                rec_line = "\nЗапись остановлена: согласие отозвано, прежний архив удалён и недоступен."
            else:
                rec_line = (f"\nПодключение: {conn_labels[info['connection_state']]}. "
                            "Запись не ведётся, политика диалога ещё не создана.")

            if info["legacy_cache_state"] == "blocked":
                cache_line = "\nКэш уведомлений: заблокирован после отзыва."
            elif info["legacy_cache_state"] == "present":
                cache_line = (f"\nКэш уведомлений: активен по старым правилам (30 дн.), "
                              f"записей в индексе — {info['legacy_cache_count']}.")
            else:
                cache_line = "\nКэш уведомлений: записей по старым правилам нет (срок хранения 30 дн.)."

            usage_line = (f"\nХранилище: версии {info['versions_count']}/{MAX_VERSIONS}, "
                          f"записи {info['messages_count']}/{MAX_MESSAGES}.")

            self.store.say(owner, headline
                           + (" Ожидается прежнее подтверждение." if info["offer"] else "")
                           + rec_line + cache_line + usage_line
                           + self._format_dialog_skips(owner, chat)
                           + self._format_limit_status(info["limit_state"])
                           + media_status)
        elif cmd == "/archive_file":
            stamp, version, scope = int(time.time()), int(parts[2]), self.scope(owner, chat)
            row = self.db.execute("""SELECT m.retain_until FROM ja_versions v JOIN ja_messages m ON m.id=v.msg
                                   WHERE v.id=? AND m.scope=? AND m.retain_until>? AND v.availability='stored'""",
                                  (version, scope, stamp)).fetchone()
            if not row or not self.access.allowed(owner, chat):
                self.store.say(owner, "Эта архивная копия недоступна.")
            else:
                boundary = self.queue_boundary()
                self.store.say(owner, "Архивное вложение недоступно для отправки.")
                self.tag(boundary, scope, min(row[0], stamp + 1800), version=version, export_page=-1)
        else:
            page = int(parts[2]) if len(parts) == 3 else 1
            if not self.access.allowed(owner, chat) or page > 1000:
                self.store.say(owner, "Экспорт доступен для активного архива, страницы 1–1000.")
            else:
                boundary = self.queue_boundary()
                scope = self.scope(owner, chat)
                deadline = int(time.time()) + 1800
                if cmd == "/archive_export_csv":
                    self.store.send("sendMessage", chat_id=owner, text="Выгрузка CSV недоступна.",
                                    _archive_csv={"chat": chat, "page": page})
                    self.tag(boundary, scope, deadline)
                else:
                    self.store.say(owner, "Запрошен экспорт архива.")
                    self.tag(boundary, scope, deadline, export_page=page)
        return True

    def revoke(self, owner, chat):
        scope = self.scope(owner, chat)
        self.access.directory.revoke(scope)
        if getattr(self.store,'ui',None):
            self.db.execute('DELETE FROM queue WHERE id IN (SELECT id FROM ju_delivery WHERE scope=?)',(scope,))
        if getattr(self.store,"voice",None):
            self.store.voice.cancel(chat)
        if self.store.memory:
            self.store.memory.disable(owner, chat)
        self.store.forget("ja_search", owner)
        self.db.execute("DELETE FROM queue WHERE id IN (SELECT id FROM ja_queue WHERE scope=?)", (scope,))
        self.db.execute("DELETE FROM state WHERE k IN (SELECT key FROM ja_cache WHERE scope=?)", (scope,))
        self.db.execute("DELETE FROM ja_messages WHERE scope=?", (scope,))
        self.store.forget("ja_offer", owner, chat)
        self.store.forget("ja_conn_mismatch", owner, chat)
        self.store.forget("ja_dialog_skips", owner, chat)
        self.store.put({"mode": "blocked"}, "ja_policy", owner, chat)
        self.store.say(owner, f"Архив чата {chat} удалён. Новые сообщения этого чата не сохраняются.")

    def storage_counts(self):
        versions = self.db.execute("SELECT COUNT(*) FROM ja_versions").fetchone()[0]
        messages = self.db.execute("SELECT COUNT(*) FROM ja_messages").fetchone()[0]
        return versions, messages

    def _limit_state(self):
        return self.store.get("ja_limit_state") or {}

    def _format_limit_status(self, state):
        if not state:
            return ""
        parts = []
        if state.get("total_skips"):
            reason = state.get("last_reason") or ""
            label = SKIP_REASONS.get(reason, reason)
            first_at = self.fmt_time(state["first_skip_at"]) if state.get("first_skip_at") else "неизвестно"
            last_at = self.fmt_time(state["last_skip_at"]) if state.get("last_skip_at") else "неизвестно"
            parts.append(f"\nПропуски по лимитам (всего): {state['total_skips']} "
                         f"(причина: {label} [{reason}], первый: {first_at}, последний: {last_at}).")
        if state.get("recovered_at"):
            parts.append(f"\nЗапись возобновлена: {self.fmt_time(state['recovered_at'])}.")
        return "".join(parts)

    def status_state(self, owner, chat, now=None):
        now = int(time.time()) if now is None else int(now)
        policy = self.policy(owner, chat)
        mode = policy.get("mode")
        if mode == "active":
            policy_state = "active"
        elif mode in ("blocked", "off"):
            policy_state = "revoked"
        else:
            policy_state = "none"

        if policy_state == "active":
            connection_state = self.access.connection_status(policy.get("cid"))
        else:
            known = self.store.get("jn_connections") or []
            if any(self.access.connected(cid) for cid in known):
                connection_state = "connected"
            elif known:
                connection_state = "disconnected"
            else:
                connection_state = "unknown"

        mismatch = self.store.get("ja_conn_mismatch", owner, chat) if policy_state == "active" else None
        archive_accessible = bool(self.access.allowed(owner, chat))
        versions_count, messages_count = self.storage_counts()
        at_version_limit = versions_count >= MAX_VERSIONS
        at_message_limit = messages_count >= MAX_MESSAGES

        if policy_state == "revoked":
            recording_state = "stopped_revoked"
        elif policy_state == "none":
            recording_state = "inactive_no_policy"
        elif connection_state == "disconnected":
            recording_state = "paused_disconnected"
        elif connection_state == "unknown":
            recording_state = "paused_unknown_connection"
        elif mismatch:
            recording_state = "paused_connection_change"
        elif at_version_limit or at_message_limit:
            recording_state = "paused_storage_limit"
        else:
            recording_state = "recording"

        legacy_cache_count = self.db.execute(
            "SELECT COUNT(*) FROM ja_cache WHERE scope=?", (self.scope(owner, chat),)
        ).fetchone()[0]
        if policy_state == "revoked":
            legacy_cache_state = "blocked"
        elif legacy_cache_count > 0:
            legacy_cache_state = "present"
        else:
            legacy_cache_state = "inactive"

        return {
            "policy": policy,
            "policy_state": policy_state,
            "connection_state": connection_state,
            "mismatch": mismatch,
            "archive_accessible": archive_accessible,
            "versions_count": versions_count,
            "messages_count": messages_count,
            "at_version_limit": at_version_limit,
            "at_message_limit": at_message_limit,
            "recording_state": recording_state,
            "legacy_cache_count": legacy_cache_count,
            "legacy_cache_state": legacy_cache_state,
            "offer": bool(self.store.get("ja_offer", owner, chat)),
            "limit_state": self._limit_state(),
            "dialog_skips": self.store.get("ja_dialog_skips", owner, chat) or {},
        }

    def _record_dialog_skip(self, owner, chat, reason, now):
        stats = _bump_skip_stats(self.store.get("ja_dialog_skips", owner, chat), reason, now)
        self.store.put(stats, "ja_dialog_skips", owner, chat)
        return stats

    def _record_limit_skip(self, owner, chat, reason, now):
        self._record_dialog_skip(owner, chat, reason, now)
        state = _bump_skip_stats(self._limit_state(), reason, now)
        versions, messages = self.storage_counts()
        if reason == "version_limit" and not state.get("blocked_versions"):
            state["blocked_versions"] = True
            state["warned_near_versions"] = True
            self.store.say(
                owner,
                f"⚠️ Запись в архив остановлена: достигнут лимит версий ({versions}/{MAX_VERSIONS}, "
                f"записей {messages}/{MAX_MESSAGES}). Новые версии пропускаются до освобождения места; "
                "уже пропущенные события автоматически не восстанавливаются.",
            )
        elif reason in ("message_limit", "message_limit_delete") and not state.get("blocked_messages"):
            state["blocked_messages"] = True
            state["warned_near_messages"] = True
            self.store.say(
                owner,
                f"⚠️ Запись в архив остановлена: достигнут лимит записей ({messages}/{MAX_MESSAGES}, "
                f"версий {versions}/{MAX_VERSIONS}). Новые записи пропускаются до освобождения места; "
                "уже пропущенные события автоматически не восстанавливаются.",
            )
        self.store.put(state, "ja_limit_state")

    def _after_storage_write(self, owner, now, *, wrote_version, wrote_message):
        versions, messages = self.storage_counts()
        old_state = self._limit_state()
        state = dict(old_state)
        recovered = []
        if state.get("blocked_versions") and (wrote_version or versions < MAX_VERSIONS):
            state["blocked_versions"] = False
            recovered.append(f"версии {versions}/{MAX_VERSIONS}")
        if state.get("blocked_messages") and (wrote_message or messages < MAX_MESSAGES):
            state["blocked_messages"] = False
            recovered.append(f"записи {messages}/{MAX_MESSAGES}")
        if recovered:
            state["recovered_at"] = int(now)
            self.store.say(
                owner,
                "✅ Место в архиве освободилось, запись возобновлена "
                f"({', '.join(recovered)}). Пропущенные за время паузы события автоматически не восстанавливаются.",
            )
        near_v = _near_limit(MAX_VERSIONS)
        near_m = _near_limit(MAX_MESSAGES)
        warnings = []
        if versions >= near_v:
            if not state.get("blocked_versions") and not state.get("warned_near_versions"):
                state["warned_near_versions"] = True
                warnings.append(f"версии {versions}/{MAX_VERSIONS}")
        elif state.get("warned_near_versions"):
            state["warned_near_versions"] = False
        if messages >= near_m:
            if not state.get("blocked_messages") and not state.get("warned_near_messages"):
                state["warned_near_messages"] = True
                warnings.append(f"записи {messages}/{MAX_MESSAGES}")
        elif state.get("warned_near_messages"):
            state["warned_near_messages"] = False
        if warnings:
            self.store.say(
                owner,
                f"⚠️ Архив заполнен не менее чем на {int(WARN_THRESHOLD * 100)}%: "
                f"{', '.join(warnings)}. При достижении предела новые события будут пропускаться.",
            )
        if state != old_state:
            self.store.put(state, "ja_limit_state")

    def _format_dialog_skips(self, owner, chat):
        stats = self.store.get("ja_dialog_skips", owner, chat) or {}
        if not stats.get("total_skips"):
            return ""
        reason = stats.get("last_reason") or ""
        label = SKIP_REASONS.get(reason, reason)
        first_at = self.fmt_time(stats["first_skip_at"]) if stats.get("first_skip_at") else "неизвестно"
        last_at = self.fmt_time(stats["last_skip_at"]) if stats.get("last_skip_at") else "неизвестно"
        return (f"\nПропуски по диалогу: {stats['total_skips']} "
                f"(последняя причина: {label} [{reason}], первый: {first_at}, последний: {last_at}).")

    @staticmethod
    def consent_boundary_reason(policy, msg):
        mid, stamp = msg.get("message_id"), msg.get("date")
        cid = msg.get("business_connection_id")
        since = policy.get("since")
        if type(mid) is not int or mid <= 0 or type(stamp) is not int or stamp <= 0:
            return "invalid_message_metadata"
        if type(since) is not int or since < 0:
            return "invalid_policy_since"
        if stamp < since:
            return "before_consent"
        if stamp == since and since > 0:
            boundary = policy.get("since_message_id")
            since_cid = policy.get("since_cid")
            if type(boundary) is not int or boundary <= 0:
                return "ambiguous_same_second"
            if since_cid is not None and cid != since_cid:
                return "ambiguous_same_second_connection"
            if mid <= boundary:
                return "before_consent"
        return None

    def track_cache(self, args: tuple, owner: int, chat: int) -> None:
        self.db.execute("INSERT OR REPLACE INTO ja_cache(key,scope) VALUES (?,?)",
                        (self.store.index(args), self.scope(owner, chat)))

    def queue_boundary(self):
        return self.db.execute("SELECT COALESCE(MAX(id),0) FROM queue").fetchone()[0]

    def tag(self, boundary, scope, deadline, *, version=None, export_page=None):
        self.db.execute("""INSERT OR IGNORE INTO ja_queue(id,scope,deadline,version,export_page)
                           SELECT id,?,?,?,? FROM queue WHERE id>?""",
                        (scope, deadline, version, export_page, boundary))

    def route(self, owner, kind, msg, now):
        chat = msg["chat"]["id"]
        cid = msg["business_connection_id"]
        if getattr(self.store, "voice", None):
            self.store.voice.observe(owner, kind, msg, now)
        sender = msg.get("from") or {}
        if (kind == "business_message" and sender.get("id") == chat and not sender.get("is_bot")
                and not msg.get("sender_business_bot")):
            raw_text = msg.get("text")
            text = raw_text.strip() if isinstance(raw_text, str) else ""
            offer = self.store.get("ja_offer", owner, chat) if text.startswith("/archive_consent ") else None
            if text == "/archive_revoke":
                self.revoke(owner, chat)
                return True
            if text.startswith("/archive_consent "):
                consent_date = msg.get("date")
                consent_mid = msg.get("message_id")
                if (offer and self.access.connected(cid)
                        and type(consent_date) is int and consent_date > 0
                        and type(consent_mid) is int and consent_mid > 0
                        and secrets.compare_digest(text.removeprefix("/archive_consent ").encode(), offer["code"].encode())):
                    self.store.put({"mode": "active", "cid": cid, "since": consent_date,
                                    "since_message_id": consent_mid, "since_cid": cid, "days": offer["days"]},
                                   "ja_policy", owner, chat)
                    self.store.forget("ja_offer", owner, chat)
                    self.store.forget("ja_conn_mismatch", owner, chat)
                    self.store.say(owner, f"Согласие получено. Архив чата {chat} включён.")
                return True
        policy = self.access.discover(owner, msg, now)
        if policy.get("mode") != "active" or policy.get("cid") != cid:
            return True
        scope = self.scope(owner, chat)
        if kind == "deleted_business_messages":
            ids = {mid: None for mid in msg.get("message_ids", ()) if type(mid) is int and mid > 0}
            if self.store.memory:
                self.store.memory.remove_sources(owner, chat, cid, ids)
            for mid in ids:
                self.mark_deleted(owner, scope, msg, mid, policy, now)
        else:
            reason = self.consent_boundary_reason(policy, msg)
            if reason is not None:
                if reason in ("ambiguous_same_second", "ambiguous_same_second_connection"):
                    self._record_dialog_skip(owner, chat, reason, now)
                return True
            self.capture(owner, scope, kind, msg, policy, now)
            if self.store.memory and not is_ephemeral(msg):
                self.store.memory.observe(owner, msg, policy, now, kind=kind)
        return True

    def select(self, identity):
        return self.db.execute("""SELECT id,retain_until,latest,latest_at,deleted
                                  FROM ja_messages WHERE identity=?""", (identity,)).fetchone()

    def capture(self, owner, scope, kind, msg, policy, now):
        mid, stamp = msg.get("message_id"), msg.get("date")
        cid, chat = msg["business_connection_id"], msg["chat"]["id"]
        if self.consent_boundary_reason(policy, msg) is not None:
            return
        identity = self.store.index(("ja_message", owner, cid, chat, mid))
        row = self.select(identity)
        # Existing records keep their agreed deadline. A missing record must not acquire
        # a new lifetime merely because its first or a repeated update arrived late.
        deadline = row[1] if row else stamp + policy["days"] * DAY
        if deadline <= now or (row and row[4]):
            return
        sender = msg.get("from") or {}
        if sender.get("id") not in (owner, chat) or sender.get("is_bot") or msg.get("sender_business_bot"):
            return
        medium, media = media_info(msg, self.media_types)
        if medium is None:
            return
        edit = msg.get("edit_date") if kind == "edited_business_message" else None
        rev_time = edit or stamp
        ephemeral = is_ephemeral(msg) or is_ephemeral(media)
        protected = (ephemeral or msg.get("has_protected_content")
                     or msg["chat"].get("has_protected_content") or "paid_media" in msg)
        file_id = media.get("file_id") if not protected else None
        classification = "restricted" if protected else "pending" if file_id else (
            "text_only" if medium == "text" else "file_unavailable")
        name = " ".join(filter(None, (sender.get("first_name"), sender.get("last_name"))))
        reply = msg.get("reply_to_message")
        reply = reply if isinstance(reply, dict) else {}
        raw_text = msg.get("text") if isinstance(msg.get("text"), str) else None
        if raw_text is None:
            caption = msg.get("caption")
            raw_text = caption if isinstance(caption, str) else ""
        data = {
            "business_connection_id": cid, "chat_id": chat, "message_id": mid,
            "sender_id": sender["id"], "sender_name": name or str(sender["id"]),
            "sender_username": sender.get("username"), "message_type": medium,
            "message_text": None if protected else raw_text,
            "media_type": medium if medium != "text" else None, "media_path": None,
            "file_id": file_id, "file_unique_id": media.get("file_unique_id") if not protected else None,
            "reply_to_message_id": reply.get("message_id"),
            "sent_at": stamp, "edited_at": edit, "is_edited": kind == "edited_business_message",
            "is_ephemeral": True if ephemeral else None, "archive_status": "recorded",
        }
        if not protected and isinstance(media.get('file_name'),str) and media['file_name']:
            data['file_name']=media['file_name'][:255]
        from journal_diff import entities
        source_entities = [] if protected else entities(msg.get('entities', msg.get('caption_entities', [])), data['message_text'] or '')
        data['text_entities'] = source_entities
        # Empty entity lists do not alter legacy fingerprints, so replay after upgrade
        # cannot create a duplicate version solely because the schema gained metadata.
        revision_data={k:v for k,v in data.items() if k!='text_entities' or v}
        revision = self.store.index(("ja_version", json.dumps(revision_data, sort_keys=True)))
        # Старые версии не содержали размера и MIME. Повтор старого события
        # оставляем без изменений, новые поля включаем в проверяемую подпись.
        if row and medium != "text" and self.db.execute(
            "SELECT 1 FROM ja_versions WHERE msg=? AND revision=?", (row[0], revision)
        ).fetchone():
            return
        size = media.get("file_size")
        if not protected and type(size) is int and 0 <= size < 2**53:
            data["file_size"] = size
            if size > MAX_FILE and file_id:
                classification = "telegram_size_limit"
        if not protected and isinstance(media.get("mime_type"), str):
            data["mime_type"] = media["mime_type"][:128]
        if "file_size" in data or "mime_type" in data:
            revision_data = {k: v for k, v in data.items() if k != "text_entities" or v}
            revision = self.store.index(("ja_version", json.dumps(revision_data, sort_keys=True)))
        if row and self.db.execute(
            "SELECT 1 FROM ja_versions WHERE msg=? AND revision=?", (row[0], revision)
        ).fetchone():
            return
        if self.at_version_limit():
            self.purge_expired_rows(now)
            row = self.select(identity)
            if self.at_version_limit():
                self._record_limit_skip(owner, chat, "version_limit", now)
                return
        if row is None and self.at_message_limit():
            self.purge_expired_rows(now)
            if self.at_message_limit():
                self._record_limit_skip(owner, chat, "message_limit", now)
                return
        was_new_row = row is None
        jo = self.store.pack({"created_at": int(now), "updated_at": int(now),
                              "business_connection_id": cid, "chat_id": chat, "message_id": mid})
        if row is None:
            ident = self.db.execute("""INSERT INTO ja_messages(scope,identity,sent_sort,retain_until,observation)
                                      VALUES(?,?,?,?,?)""", (scope, identity, stamp, deadline, jo)).lastrowid
            row = (ident, deadline, None, 0, 0)
        ident, deadline, previous, previous_time, _ = row
        blob = self.store.pack(data)
        if self.store.unpack(blob) != data:
            raise sqlite3.DataError("Invalid journal archive record")
        version = self.db.execute("""INSERT INTO ja_versions(msg,revision,data,availability,due)
                                      VALUES(?,?,?,?,?) ON CONFLICT(msg,revision) DO NOTHING""",
                                   (ident, revision, blob, classification, int(now)))
        if not version.rowcount:
            return
        self._after_storage_write(owner, now, wrote_version=True, wrote_message=was_new_row)
        if rev_time < previous_time:
            return
        self.db.execute("UPDATE ja_messages SET latest=?,latest_at=?,observation=? WHERE id=?",
                        (version.lastrowid, rev_time, jo if previous is None else self.observed_update(ident, now),
                         ident))
        if not protected:
            self.access.directory.observe(owner, msg['chat'], active=rev_time, expires=deadline, now=now)
        if kind == "edited_business_message" and sender["id"] != owner:
            old = self.version(previous)
            boundary = self.queue_boundary()
            if getattr(self.store, 'ui', None):
                self.store.ui.notification(owner, ident, previous, version.lastrowid, deadline)
            else:
                self.notify(self.store, owner, "✏️ Сообщение изменено", self.author(data), mid,
                            quotes=((f"Было · отправлено {self.fmt_time(stamp)}",
                                     self.content(old) if old else "[Предыдущая версия не получена]"),
                                    (f"Стало · изменено {self.fmt_time(edit)}", self.content(data))))
            self.tag(boundary, scope, deadline)
            if old and old.get("file_id") != data.get("file_id"):
                self.queue_media(owner, scope, deadline, previous, old)
            self.queue_media(owner, scope, deadline, version.lastrowid, data)

    def version(self, version):
        row = self.db.execute("SELECT data,availability FROM ja_versions WHERE id=?", (version,)).fetchone()
        if row is None:
            return None
        data = self.store.unpack(row[0])
        data["content_availability"] = row[1]
        return data

    def at_version_limit(self):
        return self.db.execute("SELECT COUNT(*) FROM ja_versions").fetchone()[0] >= MAX_VERSIONS

    def at_message_limit(self):
        return self.db.execute("SELECT COUNT(*) FROM ja_messages").fetchone()[0] >= MAX_MESSAGES

    def observed_update(self, ident, now):
        data = self.store.unpack(self.db.execute("SELECT observation FROM ja_messages WHERE id=?",
                                                 (ident,)).fetchone()[0])
        data["updated_at"] = int(now)
        return self.store.pack(data)

    def mark_deleted(self, owner, scope, message, mid, policy, now):
        cid, chat = message["business_connection_id"], message["chat"]["id"]
        identity = self.store.index(("ja_message", owner, cid, chat, mid))
        row = self.select(identity)
        if row and row[4]:
            return
        deadline = row[1] if row else int(now) + policy["days"] * DAY
        if deadline <= now:
            return
        was_new_row = row is None
        if was_new_row and self.at_message_limit():
            self.purge_expired_rows(now)
            if self.at_message_limit():
                self._record_limit_skip(owner, chat, "message_limit_delete", now)
                return
        observation = self.store.unpack(self.db.execute(
            "SELECT observation FROM ja_messages WHERE id=?", (row[0],)).fetchone()[0]) if row else {
                "created_at": int(now), "business_connection_id": cid, "chat_id": chat, "message_id": mid}
        observation["deletion_observed_at"] = int(now)
        observation["updated_at"] = int(now)
        blob = self.store.pack(observation)
        if row:
            self.db.execute("UPDATE ja_messages SET observation=?,deleted=1 WHERE id=?", (blob, row[0]))
        else:
            # Unknown IDs get short-lived tombstones to deduplicate notifications.
            self.db.execute("""INSERT INTO ja_messages(scope,identity,sent_sort,retain_until,observation,deleted)
                              VALUES(?,?,?,?,?,1)""", (scope, identity, int(now), min(deadline, int(now) + DAY), blob))
            self._after_storage_write(owner, now, wrote_version=False, wrote_message=True)
        version = row[2] if row else None
        data = self.version(version)
        boundary = self.queue_boundary()
        details = []
        if data:
            details.append(("Отправлено", data["sent_at"]))
        details.append(("Удаление зафиксировано", now))
        if getattr(self.store, 'ui', None):
            message_row = self.select(identity)
            self.store.ui.notification(owner, message_row[0], None, version, deadline, observed=now)
        else:
            self.notify(self.store, owner, "🗑 Удалённое сообщение",
                        self.author(data) if data else "Автор неизвестен", mid, details=details,
                        quotes=(("", self.content(data)),))
        self.tag(boundary, scope, deadline)
        if data:
            self.queue_media(owner, scope, deadline, version, data)

    @staticmethod
    def author(data):
        alias = data.get("sender_username")
        return data["sender_name"] + (f" (@{alias})" if alias else "")

    def content(self, data):
        if not data:
            return "Копии нет. Содержимое сообщения не поступило в доступный архив."
        field = data["media_type"]
        label = self.media_types[field][1] if field else ""
        text = data.get("message_text") or ""
        status = data.get("content_availability")
        if status == "restricted" or data["message_text"] is None:
            return "Содержимое недоступно: защищённое или одноразовое сообщение."
        lines = [part for part in (label, text) if part]
        if field and "file_size" in data:
            lines.append(f"Размер — {data['file_size']} байт")
        if status in MEDIA_STATUS:
            lines.append(MEDIA_STATUS[status])
        return "\n".join(lines) or "[Пустое сообщение]"

    def queue_media(self, owner, scope, deadline, version, data):
        if not data.get("file_id") or not version:
            return
        boundary = self.queue_boundary()
        method = self.media_types[data["media_type"]][0]
        self.store.send(method, chat_id=owner, **{data["media_type"]: data["file_id"]})
        self.tag(boundary, scope, deadline, version=version)

    def request_original(self, owner, version):
        """Повторная выдача по file_id не означает сохранение копии."""
        now = int(time.time())
        row = self.db.execute("""SELECT v.data,m.scope,m.retain_until FROM ja_versions v
            JOIN ja_messages m ON m.id=v.msg WHERE v.id=? AND m.retain_until>?
            AND v.availability='telegram_size_limit'""",(version,now)).fetchone()
        if not row or self.store.get("owner") != owner:
            return False
        data = self.store.unpack(row[0])
        chat = data["chat_id"]
        if (row[1]!=self.scope(owner,chat) or not self.access.allowed(owner,chat)
                or data["business_connection_id"]!=self.policy(owner,chat).get("cid")
                or not data.get("file_id") or data.get("is_ephemeral")
                or data.get("media_type") not in self.media_types):
            return False
        self.queue_media(owner,row[1],min(row[2],now+120),version,data)
        return True

    def purge_expired_rows(self, now):
        self.db.execute("DELETE FROM queue WHERE id IN (SELECT id FROM ja_queue WHERE deadline<=?)", (now,))
        self.db.execute("DELETE FROM ja_messages WHERE retain_until<=?", (now,))
        self.access.directory.cleanup(now)

    def cleanup(self, now):
        with self.db:
            self.purge_expired_rows(now)

    def open_media(self, version):
        row = self.db.execute("SELECT media,digest,suffix FROM ja_versions WHERE id=? AND availability='stored'",
                              (version,)).fetchone()
        if row is None:
            return None
        data = self.store.cipher.decrypt(row[0])
        if self.store.index(("ja_attachment", hashlib.sha256(data).hexdigest())) != row[1]:
            raise sqlite3.DataError("Archive attachment integrity failure")
        return row[2], data

    def outgoing(self, job_id, payload):
        row = self.db.execute("SELECT scope,deadline,version,export_page FROM ja_queue WHERE id=?",
                              (job_id,)).fetchone()
        if not row:
            return ("expired", None) if "_archive_csv" in payload else (None, None)
        scope, deadline, version, page = row
        if deadline <= time.time():
            return "expired", None
        if not self.access.allowed_scope(scope):
            return 'expired', None
        if "_archive_csv" in payload:
            owner = self.store.get("owner")
            request = payload["_archive_csv"]
            chat = request["chat"]
            policy = self.policy(owner, chat)
            if (not owner or payload.get("chat_id") != owner or scope != self.scope(owner, chat)
                    or policy.get("mode") != "active"):
                return "expired", None
            data = self.export_csv(scope, policy["cid"], request["page"], int(time.time()))
            return "sendDocument", ("document", "csv", data)
        if page == -1:
            try:
                media = self.open_media(version)
            except (InvalidToken, sqlite3.Error):
                print("archive: attachment_integrity_failure", flush=True)
                media = None
            return ("sendDocument", ("document", *media)) if media else (None, None)
        if page:
            data = self.export(scope, page, int(time.time()))
            return "sendDocument", ("document", "zip", data)
        if version:
            try:
                media = self.open_media(version)
            except (InvalidToken, sqlite3.Error):
                print("archive: attachment_integrity_failure", flush=True)
                media = None
            if media:
                field = next(name for name in self.media_types if name in payload)
                return None, (field, *media)
        return None, None

    def export_rows(self, scope, page, now):
        start = (page - 1) * PAGE
        return self.db.execute("""SELECT m.id,m.observation,m.retain_until,v.id FROM ja_messages m
                                  LEFT JOIN ja_versions v ON v.msg=m.id
                                  WHERE m.scope=? AND m.retain_until>?
                                  ORDER BY m.sent_sort,m.id,v.id LIMIT ? OFFSET ?""",
                               (scope, now, PAGE + 1, start)).fetchall()

    def export_csv(self, scope, connection, page, now):
        output = io.StringIO(newline="")
        table = csv.writer(output, delimiter=";")
        table.writerow(("ID сообщения", "Версия", "Автор", "Username", "Тип", "Текст",
                        "Отправлено (МСК)", "Изменено (МСК)", "Удаление зафиксировано (МСК)", "Статус"))
        for _, encrypted, _, version in self.export_rows(scope, page, now)[:PAGE]:
            observation = self.store.unpack(encrypted)
            data = self.version(version) if version is not None else None
            if data is None:
                data = {}
            removed = observation.get("deletion_observed_at")
            status = ("Удалено" if removed is not None else "Сохранено")
            restricted = data.get("content_availability") == "restricted"
            if not data or restricted:
                status += " · содержимое недоступно"
            values = (observation["message_id"], version, data.get("sender_name"),
                      data.get("sender_username"), data.get("message_type"),
                      None if restricted else data.get("message_text"),
                      self.csv_time(data.get("sent_at")), self.csv_time(data.get("edited_at")),
                      self.csv_time(removed), status)
            table.writerow(self.csv_cell(value) for value in values)
        return output.getvalue().encode("utf-8-sig")

    def csv_time(self, stamp):
        return self.fmt_time(stamp) if stamp is not None else ""

    @staticmethod
    def csv_cell(value):
        if isinstance(value, str) and (value.startswith(("\t", "\r", "\n"))
                                      or value.lstrip().startswith(("=", "+", "-", "@"))):
            return "'" + value
        return value

    def export(self, scope, page, now):
        rows = self.export_rows(scope, page, now)
        result = {"page": page, "next_page": page + 1 if len(rows) > PAGE else None, "messages": []}
        media_bytes = 0
        output = io.BytesIO()
        with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
            current = None
            for ident, observation, retain_until, version in rows[:PAGE]:
                if ident != current:
                    item = self.store.unpack(observation)
                    item["retention_until"] = retain_until
                    item["is_deleted"] = "deletion_observed_at" in item
                    item["archive_status"] = "deleted" if item["is_deleted"] else "recorded"
                    item["versions"] = []
                    result["messages"].append(item)
                    current = ident
                if version is not None:
                    data = self.version(version)
                    data["archive_version"] = version
                    data.pop("file_id", None)
                    data.pop("file_unique_id", None)
                    data["media_path"] = None
                    if data["content_availability"] == "stored" and media_bytes < MAX_EXPORT:
                        try:
                            media = self.open_media(version)
                        except (InvalidToken, sqlite3.Error):
                            media = None
                        if media and media_bytes + len(media[1]) <= MAX_EXPORT:
                            suffix, raw = media
                            suffix = suffix if re.fullmatch(r"[a-zA-Z0-9]{1,10}", suffix) else "bin"
                            data["media_path"] = f"media/{version}.{suffix}"
                            archive.writestr(data["media_path"], raw)
                            media_bytes += len(raw)
                    item["versions"].append(data)
            archive.writestr("journal.json", json.dumps(result, ensure_ascii=False).encode())
        return output.getvalue()

    def candidate(self, folder, limit=MAX_FILE):
        """Проверка доступа до загрузки. Заблокированный чат не удерживает очередь."""
        now = int(time.time())
        rows = self.db.execute("""SELECT v.id,v.data FROM ja_versions v JOIN ja_messages m ON m.id=v.msg
            WHERE v.availability='pending' AND due<=? AND m.retain_until>?
            ORDER BY due,v.id LIMIT 16""", (now, now)).fetchall()
        if not rows:
            return None
        used = self.db.execute("SELECT COALESCE(SUM(length(media)),0) FROM ja_versions").fetchone()[0]
        free = shutil.disk_usage(folder).free if folder else MAX_MEDIA+64*1024**2
        disk = free - 64*1024**2
        quota = MAX_MEDIA - used
        budget = min(limit, MAX_FILE, max(0,(min(disk,quota)-1024)*3//4))
        owner = self.store.get("owner")
        for version, blob in rows:
            data = self.store.unpack(blob)
            cid = data["business_connection_id"]
            if not self.access.allowed(owner,data["chat_id"]) or not self.access.connected(cid):
                with self.db:
                    self.db.execute("UPDATE ja_versions SET due=? WHERE id=? AND availability='pending'",(now+60,version))
                continue
            size = data.get("file_size",0)
            if not budget or size>budget:
                reason = "disk_reserve" if disk<quota else "quota"
                if size>MAX_FILE:
                    reason = "telegram_size_limit"
                elif size>limit:
                    reason = "file_too_large"
                with self.db:
                    self.db.execute("UPDATE ja_versions SET availability=? WHERE id=? AND availability='pending'",(reason,version))
                continue
            return version,data["file_id"],size or budget
        return None

    def step(self, fetch, limit=MAX_FILE):
        now = int(time.time())
        if self.future is not None:
            version, task = self.future
            if not task.done():
                return True
            self.future = None
            self.finish_fetch(version, task, now)
        row = self.candidate(self.disk_folder,limit)
        if row is None:
            return False
        version, file_id, budget = row
        if self.worker is None:
            self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="journal-media")
        self.future = (version, self.worker.submit(fetch, file_id, budget))
        return True

    def defer_capacity(self, version):
        # Временные резервы параллельных загрузок освобождаются. Не блокируем очередь.
        with self.db:
            self.db.execute("""UPDATE ja_versions SET attempts=attempts+1, due=?,
                               availability=CASE WHEN attempts>=4 THEN 'global_quota' ELSE 'pending' END
                               WHERE id=? AND availability='pending'""", (int(time.time()) + 30, version))

    def finish_fetch(self, version, task, now):
        row = self.db.execute("""SELECT v.attempts,v.data FROM ja_versions v JOIN ja_messages m ON m.id=v.msg
                                WHERE v.id=? AND v.availability='pending' AND m.retain_until>?""", (version, now)).fetchone()
        if not row:
            return
        context = self.store.unpack(row[1])
        if (not self.access.allowed(self.store.get('owner'), context['chat_id'])
                or not self.access.connected(context['business_connection_id'])):
            return
        try:
            data, suffix = task.result()
            if not data or len(data)>MAX_FILE or (context.get("file_size") and len(data)!=context["file_size"]):
                raise OSError("incomplete_file")
        except Exception as error:
            status, retry, delay = failure(error)
            if getattr(error,"category",None)=="incomplete_file" or str(error)=="incomplete_file":
                status, retry = "incomplete_file", True
            attempts = row[0] + 1
            if retry and attempts < 5:
                status = "pending"
            with self.db:
                self.db.execute("UPDATE ja_versions SET availability=?,attempts=?,due=? WHERE id=?",
                                (status, attempts, now + max(delay, 10 * 2**attempts), version))
            print("archive: " + ("download_retry" if status == "pending" else status), flush=True)
            return
        blob = self.store.cipher.encrypt(data)
        digest = self.store.index(("ja_attachment", hashlib.sha256(data).hexdigest()))
        if self.store.cipher.decrypt(blob) != data:
            raise sqlite3.DataError("Invalid encrypted attachment")
        with self.db:
            self.db.execute("""UPDATE ja_versions SET availability='stored',media=?,digest=?,suffix=?
                               WHERE id=?""", (blob, digest, suffix, version))

    def close(self):
        if self.worker is not None:
            self.worker.shutdown(wait=False, cancel_futures=True)
