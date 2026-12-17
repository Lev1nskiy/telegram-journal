"""Route one Telegram update stream to isolated Journal accounts."""

from collections import OrderedDict
from dataclasses import dataclass
import time
from journal_access import valid_connection


@dataclass
class Account:
    store: object
    diagnostics: object = None
    cleanup_at: int = 0

    def close(self):
        if self.store.probe:
            self.store.probe.close()
        self.store.archive.close()
        self.store.db.close()


class Accounts:
    CACHE_SIZE = 12
    MEDIA_WORKERS = 2

    def __init__(self, central, primary, open_account, handle, api_error, business_updates):
        self.central = central
        self.db = central.db
        self.primary = primary
        self.open_account = open_account
        self.handle = handle
        self.api_error = api_error
        self.business_updates = business_updates
        self.cache = OrderedDict()
        self.primary_owner = central.get("owner")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS journal_accounts (
                user_id INTEGER PRIMARY KEY, next_tick INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS journal_accounts_tick ON journal_accounts(next_tick, user_id);
            CREATE TABLE IF NOT EXISTS journal_connections (
                connection BLOB PRIMARY KEY, user_id INTEGER NOT NULL
            );
        """)
        with self.db:
            if self.primary_owner:
                self.db.execute("INSERT OR IGNORE INTO journal_accounts VALUES (?,0)", (self.primary_owner,))

    def registered(self, owner):
        return self.db.execute("SELECT 1 FROM journal_accounts WHERE user_id=?", (owner,)).fetchone() is not None

    def get(self, owner):
        if owner == self.primary_owner:
            return self.primary
        account = self.cache.get(owner)
        if account is None:
            if len(self.cache) >= self.CACHE_SIZE:
                for cached_owner, cached in self.cache.items():
                    if cached.store.archive.future is None:
                        break
                else:
                    raise RuntimeError("No idle Journal account to close")
                self.cache.pop(cached_owner).close()
            account = self.open_account(owner, self.registered(owner))
            if account.store.get("owner") != owner:
                account.close()
                raise RuntimeError("Journal account owner mismatch")
            self.cache[owner] = account
        self.cache.move_to_end(owner)
        return account

    @staticmethod
    def private_sender(message):
        if not isinstance(message, dict):
            return None
        chat, sender = message.get("chat"), message.get("from")
        if not isinstance(chat, dict) or not isinstance(sender, dict):
            return None
        owner = chat.get("id")
        if (chat.get("type") == "private" and type(owner) is int and 0 < owner < 2**63
                and sender.get("id") == owner and not sender.get("is_bot")):
            return owner
        return None

    @staticmethod
    def callback_sender(query, bot_id=None):
        if not isinstance(query, dict):
            return None
        message, sender = query.get('message'), query.get('from')
        if not isinstance(message, dict) or not isinstance(sender, dict):
            return None
        chat, origin = message.get('chat'), message.get('from')
        if not isinstance(chat, dict) or not isinstance(origin, dict):
            return None
        owner = sender.get('id')
        if (type(owner) is int and 0 < owner < 2**63 and not sender.get('is_bot')
                and chat.get('type') == 'private' and chat.get('id') == owner
                and origin.get('is_bot') is True
                and (bot_id is None or origin.get('id') == bot_id)
                and isinstance(query.get('id'), str)):
            return owner
        return None

    def route_business(self, update, call):
        if "business_connection" in update:
            connection = update["business_connection"]
            cid = connection["id"]
        else:
            event = next((name for name in self.business_updates if name in update), None)
            if not event:
                return None, None
            cid = update[event]["business_connection_id"]
            connection = None
        key = self.central.index(("business_route", cid))
        row = self.db.execute("SELECT user_id FROM journal_connections WHERE connection=?", (key,)).fetchone()
        if connection is None and row:
            return row[0], None
        if connection is None:
            try:
                connection = call("getBusinessConnection", business_connection_id=cid)
            except self.api_error as error:
                if error.code in (400, 403, 404):
                    return None, None
                raise
        if not valid_connection(connection, cid):
            return None, None
        owner = connection["user"]["id"]
        if connection["id"] != cid or (row and row[0] != owner) or not self.registered(owner):
            return None, None
        return owner, connection

    def _apply_update(self, store, account, update, update_id, connection, call, observed):
        # A tenant transaction may have committed just before the central cursor.
        if not store.get("account_update", update_id):
            if connection is not None and "business_connection" not in update:
                store.archive.access.remember(connection, observed)
            self.handle(store, update, None, call, account.diagnostics, observed)
            store.put(True, "account_update", update_id, expires_at=int(observed) + 2 * 86400)

    def _record_central_progress(self, owner, connection, update_id, observed):
        if owner is not None:
            self.db.execute("""INSERT INTO journal_accounts VALUES (?,0)
                ON CONFLICT(user_id) DO UPDATE SET next_tick=0""", (owner,))
            if connection is not None:
                key = self.central.index(("business_route", connection["id"]))
                self.db.execute("INSERT OR IGNORE INTO journal_connections VALUES (?,?)", (key, owner))
        self.central.put([update_id + 1, observed], "cursor")

    def process(self, update, call, observed):
        update_id = update["update_id"]
        cursor = self.central.get("cursor")
        if cursor and observed - cursor[1] < 6 * 86400 and update_id < cursor[0]:
            return
        direct = update.get("message")
        if direct is not None:
            owner, connection = self.private_sender(direct), None
        elif 'callback_query' in update:
            owner,connection=self.callback_sender(update['callback_query']),None
            if not owner or not self.registered(owner):owner=None
        else:
            owner, connection = self.route_business(update, call)
        if owner is not None:
            account = self.get(owner)
            store = account.store
            if store.db is self.db:
                with self.db:
                    self._apply_update(store, account, update, update_id, connection, call, observed)
                    self._record_central_progress(owner, connection, update_id, observed)
                if account.diagnostics:
                    account.diagnostics.observe(store, update, observed)
                return
            with store.db:
                self._apply_update(store, account, update, update_id, connection, call, observed)
            if account.diagnostics:
                account.diagnostics.observe(store, update, observed)
        with self.db:
            self._record_central_progress(owner, connection, update_id, observed)

    def tick(self, call, fetch, budget_seconds):
        now = int(time.time())
        deadline = time.monotonic() + budget_seconds
        owners = self.db.execute(
            "SELECT user_id FROM journal_accounts WHERE next_tick<=? ORDER BY next_tick,user_id LIMIT 8",
            (now,),
        ).fetchall()
        for (owner,) in owners:
            account = self.get(owner)
            store, archive = account.store, account.store.archive
            if now >= account.cleanup_at:
                store.purge_expired()
                archive.cleanup(now)
                account.cleanup_at = now + 3600
            background = bool(store.probe and store.probe.step())
            workers = sum(item.store.archive.future is not None for item in self.cache.values())
            workers += self.primary.store.archive.future is not None
            if archive.future is not None or workers < self.MEDIA_WORKERS:
                background = archive.step(fetch) or background
            reminder_wait = store.memory.step(now)

            def send(method, **params):
                if params.get("chat_id") != owner:
                    return None
                until = self.central.get("public_send_cooldown")
                if until:
                    raise self.api_error(429, max(1, until - int(time.time())))
                try:
                    return call(method, **params)
                except self.api_error as error:
                    if error.code == 429:
                        until = int(time.time()) + max(1, error.retry)
                        with self.db:
                            self.central.put(until, "public_send_cooldown", expires_at=until)
                    raise

            sent = False
            for _ in range(10 if len(owners) == 1 else 1):
                if not store.deliver(send):
                    break
                sent = True
                if time.monotonic() >= deadline:
                    break
            delay = min(reminder_wait, 1 if sent else 2 if background else 5 if store.get("ja_send_cooldown") else 25)
            with self.db:
                self.db.execute("UPDATE journal_accounts SET next_tick=? WHERE user_id=?",
                                (int(time.time()) + delay, owner))
            if time.monotonic() >= deadline:
                break
        (next_tick,) = self.db.execute("SELECT MIN(next_tick) FROM journal_accounts").fetchone()
        return min(25, max(0, next_tick - int(time.time()))) if next_tick is not None else 25

    def close(self):
        for account in self.cache.values():
            account.close()
        self.primary.close()
