"""Аварийный административный вход только в личном терминале. Не пользовательский сценарий 2FA."""
import asyncio
import base64
import json
import logging
import os
import secrets
import sys
import time
from pathlib import Path
import segno
from telethon import TelegramClient, errors
from telethon.sessions import StringSession

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))


async def sign(c):
    await c.connect()
    for _ in range(2):
        qr=await c.qr_login()
        task=asyncio.create_task(qr.wait())
        await asyncio.sleep(0)
        try:
            print('\033[?1049h\033[2J\033[H',end='',flush=True)
            segno.make(qr.url,micro=False).terminal(compact=True)
            return await task
        except asyncio.TimeoutError:
            continue
        finally:
            task.cancel()
            await asyncio.gather(task,return_exceptions=True)
            print('\033[2J\033[H\033[?1049l',end='',flush=True)
    raise TimeoutError()


async def personal_login(c):
    if not sys.stdin.isatty() or not sys.stdout.isatty() or os.geteuid()==0:
        raise PermissionError("Требуется личный терминал без root")
    print("Сеанс получит полные права аккаунта. Подтверждайте только свой QR. Не передавайте пароль оператору.")
    try:
        me=await asyncio.wait_for(sign(c),100)
    except errors.SessionPasswordNeededError:
        import termios
        loop=asyncio.get_running_loop()
        ready=loop.create_future()
        fd=sys.stdin.fileno()
        saved=termios.tcgetattr(fd)
        hidden=termios.tcgetattr(fd)
        hidden[3] &= ~(termios.ECHO|termios.ECHONL)
        hidden[3] |= termios.ICANON
        def readable():
            loop.remove_reader(fd)
            if not ready.done():ready.set_result(True)
        try:
            termios.tcsetattr(fd,termios.TCSAFLUSH,hidden)
            print('Telegram 2FA (private SSH terminal, hidden; Ctrl+C to cancel): ',end='',flush=True)
            loop.add_reader(fd,readable)
            await asyncio.wait_for(ready,180)
            secret=sys.stdin.readline().rstrip(chr(10)+chr(13))
        finally:
            loop.remove_reader(fd)
            termios.tcsetattr(fd,termios.TCSAFLUSH,saved)
            print()
        if not secret:raise EOFError()
        try:
            if not c.is_connected():await c.connect()
            me=await asyncio.wait_for(c.sign_in(password=secret),35)
        finally:del secret
    if not me or me.bot:
        raise PermissionError()
    return me


def activate(vault, owner, session):
    # Запрос отправляет тот же владелец через свой личный чат.
    with vault.lock:
        vault.db.execute("BEGIN IMMEDIATE")
        try:
            state=vault.get(owner)
            if not session or not state or state["mode"]!="personal" or state["until"]<=time.time():
                raise PermissionError("Нет действующего запроса")
            vault.put(dict(owner=owner,epoch=secrets.token_hex(16),session=session,mode="watch",snapshots={}))
        except BaseException:
            vault.db.rollback()
            raise


async def run():
    from story_bridge import Vault
    cfg=json.loads((Path(os.environ["CREDENTIALS_DIRECTORY"])/"journal-story").read_bytes())
    root=Path("/var/lib/telegram-journal-stories")
    if root.is_symlink() or root.stat().st_uid!=os.getuid() or root.stat().st_mode & 0o077:
        raise PermissionError()
    db=root/"profiles.sqlite"
    if not db.is_file() or db.is_symlink():
        raise PermissionError()
    vault=Vault(db,base64.b64decode(cfg["key"],validate=True),int(sys.argv[1]))
    c=TelegramClient(StringSession(),cfg["api_id"],cfg["api_hash"],device_model="Journal Story Insights",
                     flood_sleep_threshold=0,request_retries=0,auto_reconnect=False)
    keep=False
    try:
        me=await personal_login(c)
        activate(vault,me.id,c.session.save())
        keep=True
        print("Подключено. Проверка — /stories. Отключение — /stories_off.")
    finally:
        try:
            if not keep and c.is_connected() and await c.is_user_authorized():
                if not await c.log_out():
                    raise RuntimeError()
        finally:
            await c.disconnect()
            vault.db.close()


if __name__=="__main__":
    logging.disable(logging.CRITICAL)
    try:
        asyncio.run(run())
    except (Exception,KeyboardInterrupt):
        sys.exit("Вход прерван. Проверьте раздел Устройства в Telegram.")
