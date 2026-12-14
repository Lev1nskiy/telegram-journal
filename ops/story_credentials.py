"""Первичная настройка владельцем. Никогда не перезаписывает существующий ключ."""
import base64
from getpass import getpass
import json
import os
from pathlib import Path
import re
import sys


def main():
    if os.geteuid() or not sys.stdin.isatty():
        sys.exit("Требуется защищённый терминал администратора.")
    path = Path("/etc/telegram-journal/story.json")
    for parent in path.parents:
        if parent.is_symlink() or parent.stat().st_uid or parent.stat().st_mode & 0o022:
            sys.exit("Ненадёжный каталог конфигурации.")
    if path.exists() or Path("/var/lib/telegram-journal-stories/profiles.sqlite").exists():
        sys.exit("Существующая конфигурация или база сессий обнаружена. Создание отменено.")
    ident = getpass("api_id приложения Journal — ").strip()
    secret = getpass("api_hash приложения Journal — ").strip().lower()
    if not re.fullmatch("[1-9][0-9]{0,9}",ident) or int(ident)>=2**31 or not re.fullmatch("[a-f0-9]{32}",secret):
        sys.exit("Неверный формат реквизитов приложения.")
    os.umask(0o077)
    with path.open("x") as f:
        json.dump(dict(api_id=int(ident),api_hash=secret,key=base64.b64encode(os.urandom(32)).decode()),f)
        f.flush()
        os.fsync(f.fileno())
    print("Конфигурация создана. Служба не изменена.")


if __name__=="__main__":
    main()
