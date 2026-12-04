"""Профильный справочник только для доступного локального архива."""

from dataclasses import dataclass
from difflib import SequenceMatcher
import re
import time
import unicodedata


USERNAME = re.compile(r"[a-z0-9_]{5,32}", re.I | re.ASCII)
CONTACT_PREFIX = re.compile(r"^(@[a-z0-9_]{5,32}|(?:https?://)?t\.me/[a-z0-9_]{5,32})\s+(.+)$", re.I | re.ASCII)
LATIN = "qwertyuiop[]asdfghjkl;'zxcvbnm,."
RUSSIAN = "йцукенгшщзхъфывапролджэячсмитьбю"
WRONG_LAYOUT = str.maketrans(LATIN + RUSSIAN, RUSSIAN + LATIN)


def normalized(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().replace("ё", "е").split())


def username_filter(value):
    if value.startswith("@"):
        return value[1:]
    found = re.fullmatch(r"(?:https?://)?t\.me/([a-z0-9_]{5,32})/?", value, re.I | re.ASCII)
    return found[1] if found else None


@dataclass(frozen=True)
class Contact:
    chat: int
    name: str
    username: str
    previous: tuple
    alias: str
    favorite: bool
    active: int
    expires: int = 0
    kind: str = "private"

    def label(self, matched="", technical=False):
        marker = "★ " if self.favorite else ""
        name = self.alias or self.name or "Доступный диалог"
        historical = username_filter(normalized(matched))
        if historical and historical != self.username and historical in self.previous:
            label = f"{name[:24]} · ранее @{historical}"
        elif self.username:
            label = f"{name[:27]} · @{self.username}"
        else:
            label = name[:45]
        return marker + label + (f" · {self.chat}" if technical else "")


class ContactDirectory:
    def __init__(self, access):
        self.access, self.store, self.db = access, access.store, access.db
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS jc_contacts(
                scope BLOB PRIMARY KEY, touched INTEGER NOT NULL,
                expires INTEGER NOT NULL, data BLOB NOT NULL
            );
            CREATE INDEX IF NOT EXISTS jc_contacts_recent ON jc_contacts(touched DESC);
            CREATE INDEX IF NOT EXISTS jc_contacts_expiry ON jc_contacts(expires);
        """)

    def observe(self, owner, chat, *, active, expires, now):
        ident = chat["id"]
        if expires <= now or not self.access.allowed(owner, ident):
            return
        scope = self.store.archive.scope(owner, ident)
        row = self.db.execute(
            "SELECT touched,data FROM jc_contacts WHERE scope=? AND expires>?", (scope, now)
        ).fetchone()
        if row and active < row[0]:
            return
        previous = self.store.unpack(row[1]) if row else {}
        raw = chat.get("username")
        current = raw.lower() if isinstance(raw, str) and USERNAME.fullmatch(raw) else ""
        history = [*previous.get("previous", [])]
        if previous.get("username") and previous["username"] != current:
            history.insert(0, previous["username"])
        name = chat.get("title") or " ".join(
            chat[key] for key in ("first_name", "last_name") if isinstance(chat.get(key), str)
        )
        record = dict(chat=ident, name=name[:160] if isinstance(name, str) else "", username=current,
                      previous=list(dict.fromkeys(value for value in history if value != current))[:8],
                      alias=previous.get("alias", ""), favorite=previous.get("favorite", False),
                      kind=chat.get("type") if chat.get("type") in ("private", "group", "supergroup") else "private")
        self.db.execute(
            """INSERT INTO jc_contacts(scope,touched,expires,data) VALUES (?,?,?,?)
               ON CONFLICT(scope) DO UPDATE SET touched=excluded.touched,expires=excluded.expires,data=excluded.data""",
            (scope, active, expires, self.store.pack(record)),
        )

    def revoke(self, scope):
        self.db.execute("DELETE FROM jc_contacts WHERE scope=?", (scope,))

    def cleanup(self, now):
        self.db.execute("DELETE FROM jc_contacts WHERE expires<=?", (now,))

    def rows(self, owner, now):
        if self.store.get("owner") != owner:
            return []
        result = {}
        for scope, active, expires, data in self.db.execute(
            "SELECT scope,touched,expires,data FROM jc_contacts WHERE expires>? ORDER BY touched DESC", (now,)
        ):
            item = self.store.unpack(data)
            chat = item["chat"]
            if scope == self.store.archive.scope(owner, chat) and self.access.allowed(owner, chat):
                result[chat] = Contact(**{**item, "previous": tuple(item["previous"])},
                                       active=active, expires=expires)
        # Profiles upgraded from 2.5.1 can choose a dialog before any new event.
        for item in self.access.dialogs(limit=200):
            chat = item["chat"]
            if chat in result or item["owner"] != owner or not self.access.allowed(owner, chat):
                continue
            row = self.db.execute(
                """SELECT v.data,m.sent_sort,m.retain_until FROM ja_messages m
                   JOIN ja_versions v ON v.id=m.latest
                   WHERE m.scope=? AND m.retain_until>? AND v.availability!='restricted'
                   ORDER BY m.sent_sort DESC LIMIT 1""",
                (self.store.archive.scope(owner, chat), now),
            ).fetchone()
            if row:
                data = self.store.unpack(row[0])
                peer = data.get("sender_id") == chat
                name = data.get("sender_name", "") if peer else ""
                tag = data.get("sender_username") if peer else None
                historical = (tag.lower(),) if isinstance(tag, str) and USERNAME.fullmatch(tag) else ()
                result[chat] = Contact(chat, name, "", historical, "", False, row[1], row[2])
        return list(result.values())

    def find(self, owner, value="", *, mode="recent", now=None):
        now = int(time.time()) if now is None else now
        query = normalized(value[:160])
        rows = self.rows(owner, now)
        if mode == "favorite":
            rows = [entry for entry in rows if entry.favorite]
        elif mode == "last":
            last = self.store.get("jc_last", owner)
            rows = [entry for entry in rows if entry.chat == last]
        tag = username_filter(query)
        if tag is not None:
            rank = lambda entry: 2 if tag == entry.username else int(tag in entry.previous)
        elif query:
            def rank(entry):
                fields = [normalized(field) for field in (entry.name, entry.alias) if field]
                if query in fields:
                    return 5
                if any(query in field for field in fields):
                    return 4
                switched = query.translate(WRONG_LAYOUT)
                if switched != query and any(switched in field for field in fields):
                    return 3
                for field in fields:
                    if any(len(query) >= 4 and SequenceMatcher(None, query, part, autojunk=False).ratio() >= .8
                           for part in (field, *field.split())):
                        return 2
                if any(query == value for value in (entry.username, *entry.previous)):
                    return 1
                return 0
        else:
            rank = lambda entry: 1
        matched = [(rank(entry), entry) for entry in rows]
        return [entry for score, entry in sorted(matched, key=lambda item:
            (-item[0], -int(item[1].favorite) if mode == "all" else 0, -item[1].active, item[1].chat))
                if score]

    def choose(self, owner, chat, *, now=None):
        if not self.access.allowed(owner, chat):
            return False
        now = int(time.time()) if now is None else now
        self.store.put(chat, "jc_last", owner, expires_at=now + 86400)
        self.store.archive.track_cache(("jc_last", owner), owner, chat)
        return True

    def set_preferences(self, owner, chat, *, favorite=None, alias=None, now=None):
        if not self.access.allowed(owner, chat):
            return False
        now = int(time.time()) if now is None else now
        scope = self.store.archive.scope(owner, chat)
        row = self.db.execute("SELECT data FROM jc_contacts WHERE scope=? AND expires>?", (scope, now)).fetchone()
        if not row:
            return False
        data = self.store.unpack(row[0])
        if favorite is not None:
            data["favorite"] = bool(favorite)
        if alias is not None:
            data["alias"] = " ".join(alias.split())[:80]
        self.db.execute("UPDATE jc_contacts SET data=? WHERE scope=?", (self.store.pack(data), scope))
        return True
