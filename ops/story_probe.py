"""Разовая проверка владельцем в защищённом интерактивном терминале, до установки."""
import asyncio
import json
import os
from pathlib import Path
import sys
import time

sys.path.append("/opt/journal-story-deps-253")
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))


async def run():
    from telethon import TelegramClient, errors
    from telethon.sessions import MemorySession
    from story_service import inspect_stories
    import segno
    config = json.loads((Path(os.environ["CREDENTIALS_DIRECTORY"])/"journal-story").read_bytes())
    client = TelegramClient(MemorySession(), config["api_id"], config["api_hash"],
                            device_model="Journal Story QA",flood_sleep_threshold=0)
    try:
        await client.connect()
        login = await client.qr_login()
        waiter = asyncio.create_task(login.wait())
        await asyncio.sleep(0)
        print("Подтвердите временный пользовательский сеанс с широкими правами только своего аккаунта.")
        try:
            segno.make(login.url,micro=False).terminal(compact=True)
            me = await waiter
        finally:
            waiter.cancel()
            await asyncio.gather(waiter,return_exceptions=True)
            print("\033[2J\033[H",end="")
        if me.bot:
            raise ValueError
        data = {"owner":me.id}
        await inspect_stories(client,data,lambda:True)
        readable = any(v["seen"] and v["expiry"]>time.time() for v in data["snapshots"].values())
        return "LIVE_READ_OK" if readable else "LIVE_INCOMPLETE" if data["pause"] else "LIVE_EMPTY"
    except errors.SessionPasswordNeededError:
        return "2FA_REQUIRED"
    finally:
        try:
            if await client.is_user_authorized() and not await client.log_out():
                raise RuntimeError
        finally:
            await client.disconnect()


if __name__=="__main__":
    if not sys.stdout.isatty() or not sys.stdin.isatty() or not os.geteuid():
        sys.exit("Нужен личный интерактивный терминал без root.")
    try:
        result = asyncio.run(run())
    except (KeyboardInterrupt,Exception) as exc:
        sys.exit("Проверка прервана. Проверьте Устройства в Telegram. " + type(exc).__name__)
    print(result)
    sys.exit(0 if result=="LIVE_READ_OK" else 1)
