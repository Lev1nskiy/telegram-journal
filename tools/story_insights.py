"""Локальное наблюдение только за собственной активной историей. Состояние в памяти."""
import argparse
import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
from getpass import getpass
import re
import unicodedata


class Incomplete(Exception):
    """Снимок не годится для сравнения."""


def clean(value):
    return "".join(ch for ch in value if not unicodedata.category(ch).startswith("C"))[:100]


@dataclass(frozen=True)
class Viewer:
    user_id: int
    name: str
    username: str
    viewed: datetime | None

    def notice(self, story, detected):
        link = f"https://t.me/{self.username}" if re.fullmatch(r"[a-zA-Z0-9_]{1,32}", self.username) else ""
        viewed = self.viewed.astimezone().isoformat(timespec="seconds") if self.viewed else "не указано"
        return (f"История {story} · ранее видимая запись больше не отображается. Причина неизвестна.\n"
                f"ID {self.user_id} · {clean(self.name)} {link}\nПросмотр — {viewed}. "
                f"Обнаружено — {detected.astimezone().isoformat(timespec='seconds')}.")


class Monitor:
    def __init__(self, owner, story):
        self.scope = (owner, story)
        self.previous = {}
        self.missing = {}

    def changes(self, owner, story, snapshot):
        if (owner, story) != self.scope:
            raise ValueError("Другой владелец или история")
        if snapshot is None:
            self.previous = {}
            self.missing = {}
            return []
        notices = [v for uid, v in self.missing.items() if uid not in snapshot]
        self.missing = {uid: v for uid, v in self.previous.items() if uid not in snapshot}
        self.previous = snapshot.copy()
        return notices

    def observe(self, owner, story, snapshot, now):
        return [v.notice(story, now) for v in self.changes(owner, story, snapshot)]


async def snapshot(fetch):
    offset = ""
    seen = set()
    rows = {}
    count = None
    while offset not in seen and len(seen) < 100:
        seen.add(offset)
        page = await fetch(offset)
        if count is None:
            count = page.count
        if type(page.count) is not int or count != page.count or not 0 <= count <= 10000:
            raise Incomplete
        users = {u.id: u for u in page.users}
        for entry in page.views:
            uid = getattr(entry, "user_id", None)
            user = users.get(uid)
            if type(uid) is not int or uid <= 0 or uid in rows or not user or getattr(user, "deleted", False):
                raise Incomplete
            name = " ".join(filter(None, (getattr(user, "first_name", ""), getattr(user, "last_name", ""))))
            rows[uid] = Viewer(uid, name, user.username or "", entry.date)
        offset = page.next_offset
        if not offset:
            if len(rows) != count:
                raise Incomplete
            return rows
        if not page.views:
            raise Incomplete
    raise Incomplete


async def watch(story):
    from telethon import TelegramClient, functions, types, errors
    from telethon.sessions import MemorySession

    api_id = int(input("Личный Telegram api_id — "))
    client = TelegramClient(MemorySession(), api_id, getpass("Личный api_hash — "),
                            receive_updates=False, flood_sleep_threshold=0)
    try:
        await client.start(phone=lambda: getpass("Телефон владельца — "),
                           code_callback=lambda: getpass("Код Telegram — "),
                           password=lambda: getpass("Пароль 2FA — "))
        me = await client.get_me()
        if not me or me.bot:
            raise ValueError("Требуется пользовательский аккаунт")
        peer = types.InputPeerSelf()
        monitor = Monitor(me.id, story)

        async def fetch(offset):
            return await client(functions.stories.GetStoryViewsListRequest(
                peer=peer, id=story, offset=offset, limit=100))

        while True:
            result = await client(functions.stories.GetStoriesByIDRequest(peer=peer, id=[story]))
            if len(result.stories) != 1 or not isinstance(result.stories[0], types.StoryItem):
                break
            item = result.stories[0]
            if item.id != story or not item.out or item.expire_date <= datetime.now(timezone.utc):
                break
            try:
                current = await snapshot(fetch)
            except Incomplete:
                current = None
                print("Неполный список. Сравнение сброшено.")
            now = datetime.now(timezone.utc)
            if now >= item.expire_date:
                break
            for notice in monitor.observe(me.id, story, current, now):
                print(notice, flush=True)
            await asyncio.sleep(90)
    except errors.FloodWaitError:
        print("Telegram временно ограничил запросы. Наблюдение остановлено.")
    finally:
        try:
            if client.is_connected() and await client.is_user_authorized():
                await client.log_out()
        finally:
            await client.disconnect()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("story", type=int)
    args = parser.parse_args()
    if not 0 < args.story < 2**31:
        parser.error("Нужен положительный ID истории")
    try:
        asyncio.run(watch(args.story))
    except KeyboardInterrupt:
        pass
    except Exception as error:
        raise SystemExit("Наблюдение остановлено. " + type(error).__name__) from None
