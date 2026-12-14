"""Получить каталог и превью tgiosicons через Telegram Bot API."""
import argparse
from getpass import getpass
from html import escape
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import sys
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zipfile import ZIP_DEFLATED, ZipFile


PACK = "tgiosicons"
API = "https://api.telegram.org"
TOKEN = re.compile(r"[0-9]{6,16}:[A-Za-z0-9_-]{30,100}", re.ASCII)
ITEM = re.compile(r"[1-9][0-9]{0,19}", re.ASCII)
PREVIEW_EXTENSIONS = {".webp", ".png", ".jpg", ".jpeg", ".gif", ".webm"}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class BotApi:
    def __init__(self, token):
        if not TOKEN.fullmatch(token):
            raise ValueError("Token format")
        self.token = token
        self.opener = build_opener(NoRedirect())

    def call(self, method, **payload):
        data = json.dumps(payload).encode("utf-8")
        request = Request(f"{API}/bot{self.token}/{method}", data=data,
                          headers={"Content-Type": "application/json"})
        with self.opener.open(request, timeout=20) as response:
            document = json.loads(response.read(2 * 1024 * 1024))
        if document.get("ok") is not True:
            raise ValueError("Telegram returned a failure")
        return document["result"]

    def preview(self, file_id):
        path = self.call("getFile", file_id=file_id).get("file_path", "")
        if not all(re.fullmatch(r"[\w.-]+", part, re.ASCII) and part not in (".", "..")
                   for part in path.split("/")):
            return None
        extension = PurePosixPath(path).suffix.lower()
        if extension not in PREVIEW_EXTENSIONS:
            return None
        with self.opener.open(f"{API}/file/bot{self.token}/{path}", timeout=15) as response:
            data = response.read(512 * 1024 + 1)
        return (extension, data) if 0 < len(data) <= 512 * 1024 else None


def running_service_token():
    unit = subprocess.check_output(
        ["systemctl", "show", "telegram-journal.service", "-p", "ActiveState",
         "-p", "MainPID", "-p", "User", "-p", "WorkingDirectory"], text=True, timeout=8)
    status = dict(line.split("=", 1) for line in unit.splitlines())
    app = Path("/opt/telegram-journal/app")
    pid = int(status["MainPID"])
    if (status["ActiveState"], status["User"], status["WorkingDirectory"]) != ("active", "journal", str(app)) or pid <= 1:
        raise ValueError("Expected active service was not found")
    # Берём только BOT_TOKEN из уже выбранного окружения процесса.
    identity = Path(f"/proc/{pid}")
    if identity.stat().st_uid != os.geteuid():
        raise ValueError("Unexpected service process")
    try:
        env = identity.joinpath("environ").read_bytes()
    except PermissionError:
        env = b""
    for value in env.split(b"\0"):
        if value.startswith(b"BOT_TOKEN="):
            token = value[len(b"BOT_TOKEN="):].decode("ascii").strip()
            if token:
                return token
    secret = app / ".bot-token"
    mode = secret.lstat()
    if (not stat.S_ISREG(mode.st_mode) or mode.st_mode & 0o077
            or mode.st_uid not in (0, os.geteuid())):
        raise ValueError("Token file is not a protected regular file")
    return secret.read_text(encoding="utf-8-sig").strip()


def acquire(call, assignments, preview=None):
    pack = call("getStickerSet", name=PACK)
    if pack.get("name", "").casefold() != PACK or pack.get("sticker_type") != "custom_emoji":
        raise ValueError("Unexpected sticker set")
    metadata, files, seen = [], {}, set()
    for original in pack["stickers"]:
        custom_id = original.get("custom_emoji_id")
        supplied_emoji = original.get("emoji")
        if (original.get("type") != "custom_emoji" or not isinstance(custom_id, str)
                or not ITEM.fullmatch(custom_id) or custom_id in seen
                or not isinstance(supplied_emoji, str) or not supplied_emoji):
            raise ValueError("An element did not include Bot API custom emoji metadata")
        seen.add(custom_id)
        row = {name: original[name] for name in (
            "custom_emoji_id", "emoji", "type", "is_animated", "is_video", "needs_repainting"
        ) if name in original}
        if preview:
            source = (original.get("thumbnail") or {}).get("file_id") or original.get("file_id")
            try:
                asset = preview(source) if isinstance(source, str) else None
            except (ValueError, OSError, HTTPError):
                asset = None
            if asset:
                extension, payload = asset
                filename = f"previews/{custom_id}{extension}"
                files[filename] = payload
                row["preview"] = filename
            row["preview_status"] = "AVAILABLE" if asset else "UNAVAILABLE"
        metadata.append(row)
    if not metadata or not isinstance(assignments, dict):
        raise ValueError("Empty catalog or invalid mapping")
    if assignments:
        requested = sorted(set(assignments.values()))
        if any(key not in seen for key in requested):
            raise ValueError("Mapped icon is outside the selected pack")
        confirmed = call("getCustomEmojiStickers", custom_emoji_ids=requested)
        verified = {row.get("custom_emoji_id") for row in confirmed
                    if row.get("set_name", PACK).casefold() == PACK and row.get("type") == "custom_emoji"}
        if not set(requested) <= verified:
            raise ValueError("Mapped icon was not confirmed by Telegram")
    return dict(format=1, source=PACK, title=pack.get("title", PACK),
                stickers=metadata, assignments=assignments, verified_ids=sorted(set(assignments.values()))), files


def gallery(catalog):
    labels = {}
    for semantic, ident in catalog["assignments"].items():
        labels.setdefault(ident, []).append(semantic)
    cards = []
    for row in catalog["stickers"]:
        ident = row["custom_emoji_id"]
        path = row.get("preview")
        if path:
            media = (f'<video src="{escape(path)}" muted loop controls></video>' if path.endswith(".webm") else
                     f'<img src="{escape(path)}" width="64" height="64" alt="{escape(row["emoji"])}">')
        else:
            media = '<p class="preview">' + escape(row["emoji"]) + '</p><small>Превью недоступно</small>'
        cards.append(f'<li>{media}<code>{ident}</code><span>{escape(", ".join(labels.get(ident, [])))}</span></li>')
    return """<!doctype html><html lang="ru"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Telegram Journal · tgiosicons</title><style>
:root{color-scheme:light dark}body{font:16px system-ui;margin:2rem auto;padding:0 1rem;max-width:74rem}
ul{list-style:none;display:grid;grid-template-columns:repeat(auto-fill,minmax(9rem,1fr));gap:.75rem;padding:0}
li{border:1px solid color-mix(in srgb,currentColor 16%,transparent);border-radius:12px;padding:.75rem;
display:grid;justify-items:center;gap:.5rem;text-align:center}img,video{width:64px;height:64px;object-fit:contain}
.preview{font-size:32px;margin:.5rem}code{font-size:11px;overflow-wrap:anywhere}span{font-size:12px}
</style><h1>Telegram iOS Icons</h1><p>Каталог для просмотра. Отображение ботом проверяется отдельно.</p><ul>
""" + "\n".join(cards) + "\n</ul></html>\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="JSON без изображений")
    parser.add_argument("--mapping", type=Path, help="Ключи и реальные ID, выбранные по превью")
    parser.add_argument("--zip-stdout", action="store_true", help="Приватный ZIP с каталогом и превью")
    parser.add_argument("--from-running-service", action="store_true")
    args = parser.parse_args()
    if args.zip_stdout == bool(args.output):
        parser.error("Выберите ровно один из --output и --zip-stdout")
    try:
        if args.from_running_service:
            token = running_service_token()
        else:
            token = os.environ.get("BOT_TOKEN") or os.environ.get("TELEGRAM_BOT_TOKEN")
            if not token and not sys.stdin.isatty():
                parser.error("Нужна защищённая конфигурация действующего бота или скрытый ввод")
            token = token or getpass("Telegram Bot Token: ")
        bot = BotApi(token.strip())
        mapping = json.loads(args.mapping.read_bytes()) if args.mapping else {}
        data, files = acquire(bot.call, mapping, bot.preview if args.zip_stdout else None)
        catalog = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode()
        if args.zip_stdout:
            buffer = io.BytesIO()
            with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
                archive.writestr("catalog.json", catalog)
                archive.writestr("gallery.html", gallery(data).encode())
                for name, payload in files.items():
                    archive.writestr(name, payload)
            sys.stdout.buffer.write(buffer.getvalue())
        else:
            with args.output.open("xb") as output:
                output.write(catalog)
    except HTTPError as error:
        parser.exit(1, f"Telegram Bot API отклонил чтение каталога, HTTP {error.code}.\n")
    except (OSError, ValueError, TypeError, KeyError, AttributeError, subprocess.SubprocessError):
        parser.exit(1, "Не удалось прочитать защищённую конфигурацию или подтвердить каталог.\n")
    print(f"Иконок: {len(data['stickers'])}. Превью: {len(files)}. Назначено ключей: {len(mapping)}.",
          file=sys.stderr)


if __name__ == "__main__":
    main()
