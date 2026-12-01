"""Owner-only, paginated search without a plaintext index or external services."""
import re
import time
import unicodedata

PAGE_SIZE = 3
SCAN_LIMIT = 1500
SESSION_SECONDS = 300
MAX_RESULTS = 100
FILE_CATEGORIES = {
    "фото": "photo", "photo": "photo", "видео": "video", "video": "video",
    "кружки": "video_note", "video_note": "video_note", "голосовые": "voice", "voice": "voice",
    "документы": "document", "document": "document", "гиф": "animation", "gif": "animation",
    "стикеры": "sticker", "sticker": "sticker", "аудио": "audio", "audio": "audio",
}


def normalize(text):
    return unicodedata.normalize("NFKC", text).casefold().replace("ё", "е")


def excerpt(text, terms):
    if not text:
        return "[Без текста или подписи]"
    folded = normalize(text)
    positions = [folded.find(term) for term in terms if term in folded]
    start = max(0, min(positions) - 60) if positions else 0
    return ("…" if start else "") + text[start:start + 340] + ("…" if len(text) > start + 340 else "")


class ArchiveSearch:
    def __init__(self, store, notify, format_time):
        self.store, self.notify = store, notify
        self.archive = store.archive

    def command(self, owner, text):
        parts = text.strip().split(maxsplit=1)
        download = re.fullmatch(r"/file_([1-9][0-9]{0,15})", text.strip())
        if not download and (not parts or parts[0] not in ("/search", "/search_next", "/search_stop", "/files", "/files_next", "/files_stop")):
            return False
        if self.store.get("owner") != owner or self.archive is None:
            return True
        if download:
            self.download(owner, int(download[1]))
            return True
        key = ("ja_search", owner)
        if parts[0] in ("/search_stop", "/files_stop"):
            self.store.forget(*key)
            self.store.say(owner, "Поиск завершён.")
            return True
        if parts[0] in ("/search", "/files"):
            self.store.forget(*key)
            query = parts[1].strip() if len(parts) == 2 else ""
            scope = None
            files = parts[0] == "/files"
            optional = query.split(maxsplit=1)
            if optional and (files or len(optional) == 2) and re.fullmatch(r"[1-9][0-9]{0,15}", optional[0]):
                chat = int(optional[0])
                if not self.archive.access.allowed(owner, chat):
                    self.store.say(owner, "Обработка этого чата остановлена или подключение Telegram недоступно.")
                    return True
                scope = self.archive.scope(owner, chat)
                query = optional[1].strip() if len(optional) == 2 else ""
            medium = FILE_CATEGORIES.get(normalize(query)) if files and query else None
            if files and query and medium is None:
                self.store.say(owner, "Файлы: /files или /files ID_чата. Фильтры: фото, видео, кружки, "
                               "голосовые, документы, гиф, стикеры, аудио. Пример: /files фото.")
                return True
            if not files and (not query or len(query) > 200):
                self.store.say(owner, "Поиск: /search слово или /search ID_чата запрос. "
                               "До 200 символов. Следующая страница: /search_next.")
                return True
            session = {"terms": [] if files else normalize(query).split(), "mode": "files" if files else "search",
                       "medium": medium, "cursor": None, "seen": [], "found": 0,
                       "scope": scope.hex() if scope is not None else None,
                       "until": int(time.time()) + SESSION_SECONDS}
        else:
            session = self.store.get(*key)
            if not session:
                self.store.say(owner, "Активного поиска нет. Начни с /search запрос или /files.")
                return True
            if parts[0] == "/files_next" and session.get("mode") != "files":
                self.store.say(owner, "Сначала открой список файлов: /files.")
                return True
        self.page(owner, session)
        return True

    def download(self, owner, version):
        row = self.store.db.execute("""SELECT v.data,m.scope FROM ja_versions v
            JOIN ja_messages m ON m.id=v.msg WHERE v.id=? AND v.availability='stored' AND m.retain_until>?""",
                                    (version, int(time.time()))).fetchone()
        if row:
            data = self.archive.version(version, scope=row[1])
            if data is None:
                return
            chat = data["chat_id"]
            policy = self.archive.policy(owner, chat)
            if row[1] == self.archive.scope(owner, chat) and self.archive.access.allowed(owner, chat):
                self.archive.command(owner, f"/archive_file {chat} {version}")
                return
        self.store.say(owner, "Эта архивная копия недоступна.")

    def page(self, owner, session):
        now = int(time.time())
        files = session.get("mode") == "files"
        scope = bytes.fromhex(session["scope"]) if session["scope"] else None
        condition, parameters = "m.retain_until>?", [now]
        if scope is not None:
            condition += " AND m.scope=?"
            parameters.append(scope)
        if session["cursor"] is not None:
            condition += " AND (m.sent_sort,m.id,v.id)<(?,?,?)"
            parameters.extend(session["cursor"])
        rows = self.store.db.execute(f"""
            SELECT m.sent_sort,m.id,v.id,m.scope,m.retain_until,m.latest,m.deleted,
                   m.observation,v.data,v.availability
            FROM ja_messages m JOIN ja_versions v ON v.msg=m.id
            WHERE {condition}
            ORDER BY m.sent_sort DESC,m.id DESC,v.id DESC LIMIT ?
        """, [*parameters, SCAN_LIMIT + 1]).fetchall()
        seen = set(session["seen"])
        hits, scanned = 0, 0
        for stamp, ident, version, row_scope, deadline, latest, deleted, observation, blob, availability in rows[:SCAN_LIMIT]:
            scanned += 1
            session["cursor"] = [stamp, ident, version]
            if ident in seen or availability == "restricted":
                continue
            data = self.archive.version(version, message=ident, scope=row_scope)
            if data is None:
                continue
            chat = data["chat_id"]
            policy = self.archive.policy(owner, chat)
            if (row_scope != self.archive.scope(owner, chat) or not self.archive.access.allowed(owner, chat)
                    or data.get("message_text") is None):
                continue
            medium = data.get("media_type")
            if files and (availability != "stored" or not medium or session["medium"] and medium != session["medium"]):
                continue
            label = self.archive.media_types[medium][1] if medium else "Текст"
            body = data.get("message_text") or ""
            haystack = normalize("\n".join((body, data["sender_name"], data.get("sender_username") or "", label)))
            if not all(term in haystack for term in session["terms"]):
                continue
            seen.add(ident)
            hits += 1
            session["found"] += 1
            boundary = self.archive.queue_boundary()
            details = [("Отправлено", data["sent_at"])]
            if data.get("edited_at"):
                details.append(("Версия от", data["edited_at"]))
            if deleted:
                removed = self.store.unpack(observation).get("deletion_observed_at")
                details.append(("Удаление зафиксировано", removed))
            snippet = excerpt(body, session["terms"])
            if availability == "stored" and medium:
                snippet += f"\n\nСкачать: /file_{version}"
            title = "🔎 Найдено · удалённое сообщение" if deleted else "🔎 Найдено в архиве"
            if files:
                title = "📁 Файл · сообщение удалено" if deleted else "📁 Файл из архива"
            self.notify(self.store, owner, title, self.archive.author(data), data["message_id"],
                        details=details, quotes=((label + (" · предыдущая версия" if version != latest else ""), snippet),))
            self.archive.tag(boundary, row_scope, min(deadline, session["until"]))
            if hits >= PAGE_SIZE or session["found"] >= MAX_RESULTS:
                break
        more = scanned < len(rows) and session["found"] < MAX_RESULTS
        if more:
            session["seen"] = sorted(seen)
            self.store.put(session, "ja_search", owner, expires_at=session["until"])
        else:
            self.store.forget("ja_search", owner)
        if hits:
            status = f"На этой странице: {hits}. Всего найдено: {session['found']}."
        else:
            status = "На этом участке архива совпадений нет." if more else "Больше совпадений нет."
        next_command, stop_command = ("/files_next", "/files_stop") if files else ("/search_next", "/search_stop")
        status += f" Продолжить: {next_command}. Остановить: {stop_command}." if more else " Поиск завершён."
        if session["found"] >= MAX_RESULTS:
            status += " Достигнут лимит 100 результатов; уточни запрос."
        self.store.say(owner, status)
