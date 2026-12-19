"""Аудитория объявлений: только владельцы зарегистрированных личных профилей.

Реестр — зашифрованная проекция существующих Accounts/NativeAccess, не второй
список доступа к диалогам. Не читает собеседников/сообщения личного архива.
"""
import time
import asyncio
import sqlite3

from journal_access import valid_connection

CATEGORIES = {"updates": "Обновления", "service": "Сервисные объявления", "news": "Новости"}
EXCLUSIONS = ("PROFILE_INCOMPLETE", "NO_ACTIVE_CONNECTION", "NOTIFICATION_DISABLED",
              "BOT_BLOCKED", "PRIVATE_CHAT_UNAVAILABLE", "PLATFORM_RESTRICTED", "DELIVERY_UNKNOWN")


def positive_id(value):
    return type(value) is int and 0 < value < 2**63


def preferences(store):
    saved = store.get("broadcast_preferences", store.get("owner"))
    if saved is None:
        saved = {}
    if not isinstance(saved, dict) or any(k in saved and type(saved[k]) is not bool for k in CATEGORIES):
        raise ValueError("Повреждены настройки уведомлений")
    return {category: saved.get(category, True) for category in CATEGORIES}


def profile_facts(account, category, expected_owner=None):
    if category not in CATEGORIES:
        raise ValueError("Неизвестная категория уведомлений")
    store = account.store
    owner = store.get("owner")
    facts = {"owner": owner, "eligible": False, "reason": "PROFILE_INCOMPLETE", "connections": [],
             "connection_count": 0, "connection_verified_at": None, "private_chat_id": None,
             "delivery_permission_state": "UNKNOWN", "delivery_state": "UNKNOWN"}
    if not positive_id(owner) or expected_owner is not None and owner != expected_owner:
        return facts
    known = store.get("jn_connections")
    if known is None:
        known = []
    if not isinstance(known, list) or len(known) > 64 or any(not isinstance(cid, str) or not cid for cid in known):
        return facts
    active = list(dict.fromkeys(cid for cid in known if store.get("conn", cid) is True))
    valid = []
    for cid in active:
        connection = store.get("jn_connection", cid)
        if connection is None:
            continue  # Старое conn=True проверяется через GET перед отправкой.
        if not valid_connection(connection, cid, owner) or not connection["is_enabled"]:
            return facts
        valid.append(connection)
    facts.update(connections=active, connection_count=len(active))
    if valid:
        facts["connection_verified_at"] = max((c.get("observed_at", 0) for c in valid
                                                if type(c.get("observed_at", 0)) is int), default=0) or None
    try:
        facts["notification_preferences"] = preferences(store)
    except ValueError:
        return facts
    channel = store.get("jb_private_channel", owner)
    if channel is not None and not isinstance(channel, dict):
        return facts
    channel = channel or {}
    facts["delivery_state"] = channel.get("delivery_state", "UNKNOWN")
    facts["last_delivery_at"] = channel.get("last_delivery_at")
    facts["last_delivery_error_category"] = channel.get("last_error")
    if not active:
        facts["reason"] = "NO_ACTIVE_CONNECTION"
        return facts
    if not facts["notification_preferences"][category]:
        facts["reason"] = "NOTIFICATION_DISABLED"
        return facts
    if store.get("broadcast_blocked", owner) or channel.get("delivery_state") == "BOT_BLOCKED":
        facts["reason"] = "BOT_BLOCKED"
        return facts
    if channel.get("delivery_state") in ("PRIVATE_CHAT_UNAVAILABLE", "PLATFORM_RESTRICTED"):
        facts["reason"] = channel["delivery_state"]
        return facts
    if channel.get("permission") == "REVOKED":
        facts["reason"] = "PRIVATE_CHAT_UNAVAILABLE"
        return facts
    if channel.get("permission") == "PRIVATE_INTERACTION" and channel.get("chat_id") == owner:
        chat, permission = owner, "PRIVATE_INTERACTION"
    elif store.get("broadcast_started", owner) is True:
        chat, permission = owner, "START_EVENT"
    else:
        # Accounts создаёт профиль после проверенного private_sender. Валидная
        # привязка BusinessConnection даёт адрес старого владельца; это не новый
        # /start и не утверждение, что Telegram уже принял будущее сообщение.
        addresses = {c["user_chat_id"] for c in valid if positive_id(c.get("user_chat_id"))}
        if len(addresses) != 1:
            facts["reason"] = "DELIVERY_UNKNOWN"
            return facts
        chat, permission = addresses.pop(), "LEGACY_REGISTERED_PROFILE"
    facts.update(private_chat_id=chat, delivery_permission_state=permission,
                 eligible=True, reason="ELIGIBLE")
    return facts


def observe_private(account, owner, observed=None):
    """Вызывается только для аутентифицированного message в личном чате бота."""
    store = account.store
    if not positive_id(owner) or store.get("owner") != owner:
        return
    previous = store.get("jb_private_channel", owner)
    previous = previous if isinstance(previous, dict) else {}
    observed = time.time() if observed is None else observed
    if observed <= previous.get("observed_at", 0):
        return
    recovered = observed >= previous.get("last_error_at", 0)
    with store.db:
        store.put({**previous, "permission": "PRIVATE_INTERACTION", "chat_id": owner,
                   "delivery_state": "AVAILABLE" if recovered else previous.get("delivery_state", "UNKNOWN"),
                   "observed_at": observed, "last_error": None if recovered else previous.get("last_error")},
                  "jb_private_channel", owner)
        if recovered:
            store.forget("broadcast_blocked", owner)


def delivery_result(account, status, category=None, chat_id=None, message_id=None, bot_id=None):
    store = account.store
    owner = store.get("owner")
    previous = store.get("jb_private_channel", owner)
    value = previous if isinstance(previous, dict) else {}
    value = {**value, "delivery_state": status, "last_error": category}
    if status == "API_ACCEPTED":
        value["last_delivery_at"] = time.time()
    elif category:
        value["last_error_at"] = time.time()
    with store.db:
        store.put(value, "jb_private_channel", owner)
        if status == "BOT_BLOCKED":
            store.put(True, "broadcast_blocked", owner)
        if status == "API_ACCEPTED" and type(message_id) is int and bot_id is not None and message_id > 0:
            from journal_screen import external_delivered
            external_delivered(store, owner, bot_id, "sendMessage",
                               {"chat": {"id": owner}, "message_id": message_id})


class BroadcastAudienceRegistry:
    def __init__(self, runtime):
        self.runtime, self.db, self.store = runtime, runtime.db, runtime.central
        self.db.executescript("""
          CREATE TABLE IF NOT EXISTS jb_audience(recipient INTEGER PRIMARY KEY,data BLOB NOT NULL,updated REAL NOT NULL);
          CREATE TABLE IF NOT EXISTS jb_schema(name TEXT PRIMARY KEY,version INTEGER NOT NULL);
          INSERT OR IGNORE INTO jb_schema VALUES ('audience',1);
        """)

    def remember(self, owner, facts):
        row = self.db.execute("SELECT data FROM jb_audience WHERE recipient=?", (owner,)).fetchone()
        if row:
            try:
                if self.store.unpack(row[0]) == facts:
                    return
            except Exception:
                pass  # Повреждённая производная проекция перестраивается из профиля.
        with self.db:
            self.db.execute("INSERT INTO jb_audience VALUES (?,?,?) ON CONFLICT(recipient) DO UPDATE SET data=excluded.data,updated=excluded.updated",
                            (owner, self.store.pack(facts), time.time()))

    async def resolve(self, owner, category, refresh=False):
        if not self.db.execute("SELECT 1 FROM journal_accounts WHERE user_id=?", (owner,)).fetchone():
            return {"eligible": False, "reason": "PROFILE_INCOMPLETE", "connections": [], "connection_count": 0}
        try:
            facts = await self.runtime.work(owner, profile_facts, category, owner)
            if refresh and facts["connections"]:
                accepted = []
                for cid in facts["connections"]:
                    accepted.append(await self.runtime.refresh_access(owner, cid, force=True))
                facts = await self.runtime.work(owner, profile_facts, category, owner)
                if not any(accepted):
                    facts.update(eligible=False, reason="NO_ACTIVE_CONNECTION")
        except self.runtime.bot.ApiError:
            raise
        except sqlite3.OperationalError:
            raise
        except Exception:
            facts = {"eligible": False, "reason": "PROFILE_INCOMPLETE", "connections": [], "connection_count": 0}
        self.remember(owner, facts)
        return facts

    async def snapshot(self, category, *, refresh=False, limit=10000):
        owners = [row[0] for row in self.db.execute("SELECT user_id FROM journal_accounts ORDER BY user_id LIMIT ?", (limit + 1,))]
        if len(owners) > limit:
            raise ValueError("Более 10000 профилей: требуется разделение аудитории")
        excluded, recipients, addresses = {reason: 0 for reason in EXCLUSIONS}, [], {}
        active_profiles = connections = 0
        pending=iter(owners);resolved={}
        async def worker():
            for owner in pending:
                try:resolved[owner]=await self.resolve(owner,category,refresh)
                except self.runtime.bot.ApiError:resolved[owner]={"eligible":False,"reason":"DELIVERY_UNKNOWN","connection_count":0}
        await asyncio.gather(*(worker() for _ in range(min(4,len(owners)))))
        for owner in owners:
            try:
                facts = resolved[owner]
            except self.runtime.bot.ApiError:
                facts = {"eligible": False, "reason": "DELIVERY_UNKNOWN", "connection_count": 0}
                self.remember(owner, facts)
            connections += facts.get("connection_count", 0)
            active_profiles += bool(facts.get("connection_count"))
            if facts["eligible"]:
                recipients.append(owner)
                addresses[owner] = facts["private_chat_id"]
            else:
                excluded[facts["reason"]] += 1
        return {"profiles": len(owners), "active_profiles": active_profiles, "connections": connections,
                "eligible": len(recipients), "excluded": excluded, "recipients": recipients,
                "addresses": addresses}
