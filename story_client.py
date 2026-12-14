"""Story Insights. Клиент владельца с временной сессией в памяти."""
import asyncio
import sys
from getpass import getpass
import re
import time

from telethon import TelegramClient, functions, types, errors
from telethon.sessions import MemorySession
from story_bridge import seal
from tools.story_insights import Monitor, Incomplete, snapshot, clean


def authorization(messages, bot, owner, now):
    for msg in messages:
        if msg.sender_id != bot or msg.out or msg.fwd_from or msg.via_bot_id:
            continue
        text = msg.raw_text or ""
        if text.startswith("Story Insights отключён"):
            return None
        match = re.search(r"\nSI1 (\d+) (\d+) ([\w-]{43}=)$", text, re.ASCII)
        if match:
            if int(match[1]) != owner or int(match[2]) <= now:
                return None
            return match[3], int(match[2])
    return None


async def active(client):
    data = await client(functions.stories.GetPeerStoriesRequest(peer=types.InputPeerSelf()))
    return {s.id: s for s in data.stories.stories if isinstance(s, types.StoryItem)
            and s.out and s.expire_date and s.expire_date.timestamp() > time.time()}


async def read(client, story):
    async def fetch(offset):
        page = await client(functions.stories.GetStoryViewsListRequest(
            peer=types.InputPeerSelf(), id=story, offset=offset, limit=100))
        if any(not isinstance(v, types.StoryView) for v in page.views):
            raise Incomplete
        return page
    return await snapshot(fetch)


async def follow(client, owner, bot, token, story, sleep=asyncio.sleep):
    monitor = Monitor(owner, story)
    pending = {}
    last = 0
    delay = 90
    while time.time() < token[1]:
        try:
            if not client.is_connected():
                await client.connect()
            now = int(time.time())
            if now-last > 240:
                monitor.changes(owner, story, None)
            current = authorization(await client.get_messages(bot, limit=50), bot.id, owner, now)
            if current != token:
                print("Разрешение больше не найдено. Проверьте /stories.")
                return
            item = (await active(client)).get(story)
            if item is None:
                return
            expiry = int(item.expire_date.timestamp())
            rows = await read(client, story)
            last = int(time.time())
            if last >= min(expiry, token[1]):
                return
            for v in monitor.changes(owner, story, rows):
                viewed = int(v.viewed.timestamp()) if v.viewed else 0
                event = [story, v.user_id, clean(v.name), v.username, viewed, last, expiry]
                pending[v.user_id] = (last, seal(token[0], owner, event))
            for uid, (detected, packet) in list(pending.items()):
                if uid in rows or time.time()-detected > 600:
                    del pending[uid]
                    continue
                if time.time() >= min(expiry, token[1]):
                    return
                await client.send_message(bot, packet, parse_mode=None, link_preview=False, silent=True)
                del pending[uid]
                await sleep(1.2)
            print(time.strftime("%H:%M:%S"), "Список получен. Наблюдение активно.", flush=True)
            delay = 90
        except Incomplete:
            monitor.changes(owner, story, None)
            print("Неполная выборка. Сравнение сброшено.")
        except errors.FloodWaitError as exc:
            monitor.changes(owner, story, None)
            delay = max(90, exc.seconds + 2)
            print("Пауза по требованию Telegram, секунд", delay)
        except (OSError, asyncio.TimeoutError, errors.ServerError):
            monitor.changes(owner, story, None)
            delay = min(delay * 2, 600)
            print("Нет связи. Повтор через", delay, "с.")
        await sleep(max(0, min(delay, token[1]-time.time(), expiry-time.time() if last else delay)))


async def run(check=False):
    print("Story Insights · вход только на этом компьютере. Сеанс не записывается на диск.")
    username = "" if check else input("@имя действующего бота Journal — ").strip().lstrip("@")
    if not check and not re.fullmatch(r"[a-zA-Z0-9_]{4,32}", username):
        raise ValueError
    api_id = int(input("Личный api_id с my.telegram.org — "))
    api_hash = getpass("Личный api_hash (ввод скрыт) — ").strip()
    if not re.fullmatch("[a-fA-F0-9]{32}", api_hash):
        raise ValueError
    client = TelegramClient(MemorySession(), api_id, api_hash, receive_updates=False,
                            flood_sleep_threshold=0, request_retries=2)
    try:
        await client.start(phone=lambda: getpass("Телефон с кодом страны — "),
                           code_callback=lambda: getpass("Код Telegram — "),
                           password=lambda: getpass("Пароль 2FA — "))
        me = await client.get_me()
        if not me or me.bot:
            raise ValueError
        if not check:
            bot = await client.get_entity("@" + username)
            if not isinstance(bot, types.User) or not bot.bot:
                raise ValueError
            token = authorization(await client.get_messages(bot, limit=50), bot.id, me.id, time.time())
            if not token:
                print("Откройте личный чат Journal и нажмите /stories_on. Затем запустите клиент заново.")
                return
        items = await active(client)
        if not items:
            print("Сначала опубликуйте историю на своём аккаунте.")
            return
        for number, item in items.items():
            print(number, "· опубликована", item.date.astimezone().strftime("%d.%m %H:%M"))
        story = next(iter(items)) if len(items) == 1 else int(input("Номер своей истории — "))
        if story not in items:
            raise ValueError
        if check:
            rows = await read(client, story)
            if time.time() >= items[story].expire_date.timestamp():
                raise Incomplete
            print("LIVE_READ_OK" if rows else "LIVE_EMPTY", "· проверено только чтение. Отправки нет.")
            return
        print("Наблюдение за историей", story, "· сверните окно. Остановка — Ctrl+C.")
        await follow(client, me.id, bot, token, story)
    finally:
        try:
            if not client.is_connected() or not await client.log_out():
                print("Проверьте активные устройства Telegram и завершите сеанс клиента.")
        finally:
            await client.disconnect()


if __name__ == "__main__":
    try:
        asyncio.run(run("--check" in sys.argv))
    except KeyboardInterrupt:
        pass
    except Exception as exc:
        print("Наблюдение остановлено.", type(exc).__name__, "Проверьте подключение и активные сеансы.")
    input("Сеанс завершён. Нажмите Enter для выхода.")
