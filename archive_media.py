"""Bounded Telegram Bot API file transport for consented ordinary attachments."""
import json
import re
import secrets
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

MAX_FILE = 20 * 1024 * 1024
FILE_ROUTE = "https://api.telegram.org/file/bot"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def hardened_opener():
    """Disable ambient proxies and redirects for bot-token URLs."""
    return build_opener(ProxyHandler({}), NoRedirect())


class MediaUnavailable(Exception):
    def __init__(self, reason):
        self.reason = reason
        super().__init__(reason)


def size_reason(size, limit):
    if size > MAX_FILE:
        return "telegram_size_limit"
    return "quota" if limit < MAX_FILE else "file_too_large"


def fetch_file(call, token, file_id, limit):
    info = call("getFile", file_id=file_id)
    path = info.get("file_path") if isinstance(info, dict) else None
    if not isinstance(path, str) or not all(
        re.fullmatch(r"[\w.-]+", part, re.ASCII) and part not in (".", "..")
        for part in path.split("/")
    ):
        raise MediaUnavailable("file_unavailable")
    expected = info.get("file_size")
    if isinstance(expected, int) and expected > limit:
        raise MediaUnavailable(size_reason(expected, limit))
    address = FILE_ROUTE + token + "/" + quote(path, safe="/")
    with hardened_opener().open(address, timeout=12) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise MediaUnavailable(size_reason(len(data), limit))
    if not data or (isinstance(expected, int) and len(data) != expected):
        raise OSError("Incomplete Telegram file")
    return data, path.rsplit("/", 1)[-1].rsplit(".", 1)[-1][:10]


def multipart(params, attachment):
    field, suffix, data = attachment[:3]
    suffix = suffix if re.fullmatch(r"[a-z0-9]{1,10}", suffix, re.I | re.ASCII) else "bin"
    filename = attachment[3] if len(attachment) > 3 else f"journal.{suffix}"
    if not isinstance(filename, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", filename):
        filename = f"journal.{suffix}"
    content_type = ("text/markdown; charset=utf-8" if filename.lower().endswith(".md")
                    else "application/octet-stream")
    boundary = secrets.token_hex(20)
    parts = []
    for name, value in params.items():
        if name == field:
            continue
        value = value if isinstance(value, str) else json.dumps(value)
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
    parts.append(
        f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; '
        f'filename="{filename}"\r\nContent-Type: {content_type}\r\n\r\n'.encode()
    )
    parts.extend((data, f"\r\n--{boundary}--\r\n".encode()))
    return b"".join(parts), "multipart/form-data; boundary=" + boundary


def failure(error):
    if isinstance(error, MediaUnavailable):
        return error.reason, False, 0
    if getattr(error, "category", None) == "telegram_size_limit":
        return "telegram_size_limit", False, 0
    code = getattr(error, "code", None)
    if code == 429:
        return "telegram_rate_limit", True, getattr(error, "retry", 5)
    if code in (400, 401, 403, 404) or isinstance(error, HTTPError) and code < 500:
        return "file_unavailable", False, 0
    if isinstance(error, (OSError, URLError)) or isinstance(code, int) and code >= 500:
        return "download_failed", True, 0
    return "download_failed", False, 0
