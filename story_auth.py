"""Короткоживущий HTTPS-интерфейс подтверждения 2FA.

Сервер отдаёт только статическую страницу и два JSON-метода. Пароль
обрабатывается в браузере; сюда приходит лишь SRP-доказательство.
"""
import asyncio
import json
from pathlib import Path
import re
import ssl

MAX_HEADER = 16 * 1024
MAX_BODY = 8 * 1024
ROOT = Path(__file__).resolve().parent
STATIC = {
    "/story-auth/": ("story_auth.html", "text/html; charset=utf-8"),
    "/story-auth/index.html": ("story_auth.html", "text/html; charset=utf-8"),
    "/story-auth/app.js": ("story_auth.js", "text/javascript; charset=utf-8"),
    "/story-auth/style.css": ("story_auth.css", "text/css; charset=utf-8"),
}
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
       "img-src 'self' data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
REASONS = {
    200: "OK", 204: "No Content", 301: "Moved Permanently", 400: "Bad Request",
    403: "Forbidden", 404: "Not Found", 405: "Method Not Allowed", 410: "Gone",
    413: "Payload Too Large", 415: "Unsupported Media Type",
    429: "Too Many Requests", 500: "Internal Server Error", 503: "Service Unavailable",
}


class AuthError(Exception):
    def __init__(self, code, status=400, *, data=None):
        super().__init__(code)
        self.code = code
        self.status = status
        self.data = data or {}


def validate_origin(value):
    if not isinstance(value, str) or not value or len(value) > 200 or value != value.strip():
        raise ValueError("STORY_AUTH_ORIGIN")
    from urllib.parse import urlsplit
    parts = urlsplit(value)
    if (parts.scheme != "https" or not parts.hostname or parts.username is not None
            or parts.password is not None or parts.path not in ("", "/")
            or parts.query or parts.fragment):
        raise ValueError("STORY_AUTH_ORIGIN")
    try:
        port = parts.port
    except ValueError:
        raise ValueError("STORY_AUTH_ORIGIN") from None
    host = parts.hostname
    if ":" in host:
        host = "[" + host + "]"
    return "https://" + host + (f":{port}" if port and port != 443 else "")


def parse_listen(value):
    if not isinstance(value, str) or len(value) > 120:
        raise ValueError("STORY_AUTH_LISTEN")
    value = value.strip()
    if value.startswith("["):
        end = value.find("]")
        if end < 0 or value[end + 1:end + 2] != ":":
            raise ValueError("STORY_AUTH_LISTEN")
        host, port = value[1:end], value[end + 2:]
    else:
        if value.count(":") != 1:
            raise ValueError("STORY_AUTH_LISTEN")
        host, port = value.rsplit(":", 1)
    if not host or not re.fullmatch(r"[0-9]{1,5}", port):
        raise ValueError("STORY_AUTH_LISTEN")
    number = int(port)
    if not 0 <= number <= 65535:
        raise ValueError("STORY_AUTH_LISTEN")
    from ipaddress import ip_address
    try:
        address = ip_address(host)
    except ValueError:
        if not re.fullmatch(r"[A-Za-z0-9.-]{1,253}", host):
            raise ValueError("STORY_AUTH_LISTEN") from None
        address = None
    return host, number, bool(address and address.is_loopback) or host == "localhost"


class AuthServer:
    def __init__(self, service, listen, origin, cert=None, key=None):
        self.service = service
        self.origin = validate_origin(origin)
        self.host, self.port, loopback = parse_listen(listen)
        if bool(cert) != bool(key):
            raise ValueError("STORY_AUTH_TLS")
        self.ssl = None
        if cert:
            if not Path(cert).is_file() or not Path(key).is_file():
                raise ValueError("STORY_AUTH_TLS")
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.minimum_version = ssl.TLSVersion.TLSv1_2
            context.load_cert_chain(certfile=str(cert), keyfile=str(key))
            self.ssl = context
        elif not loopback:
            raise ValueError("STORY_AUTH_TLS_REQUIRED")
        self.server = None
        self.slots = asyncio.Semaphore(64)
        self.files = {}
        for route, (name, content_type) in STATIC.items():
            self.files[route] = ((ROOT / name).read_bytes(), content_type)

    @property
    def bound_port(self):
        return self.server.sockets[0].getsockname()[1] if self.server and self.server.sockets else self.port

    async def start(self):
        self.server = await asyncio.start_server(
            self.handle, self.host, self.port, ssl=self.ssl, limit=64 * 1024,
            reuse_address=True)
        return self

    async def close(self):
        if self.server is not None:
            self.server.close()
            try:
                await asyncio.wait_for(self.server.wait_closed(), 5)
            except (TimeoutError, asyncio.CancelledError):
                pass
            self.server = None

    @staticmethod
    def _response(status, content_type, body, extra=None):
        headers = [
            f"HTTP/1.1 {status} {REASONS.get(status, 'OK')}",
            f"Content-Type: {content_type}",
            f"Content-Length: {len(body)}",
            "Cache-Control: no-store",
            "Pragma: no-cache",
            "X-Content-Type-Options: nosniff",
            "Referrer-Policy: no-referrer",
            "X-Frame-Options: DENY",
            "Permissions-Policy: camera=(), microphone=(), geolocation=()",
            "Content-Security-Policy: " + CSP,
            "Connection: close",
        ]
        if extra:
            headers.extend(extra)
        return ("\r\n".join(headers) + "\r\n\r\n").encode("ascii") + body

    @staticmethod
    def _json(status, payload):
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        return AuthServer._response(status, "application/json; charset=utf-8", body)

    async def _serve(self, reader, writer):
        try:
            head = await reader.readuntil(b"\r\n\r\n")
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            return
        if len(head) > MAX_HEADER:
            writer.write(self._json(413, {"ok": False, "code": "too_large"}))
            await writer.drain()
            return
        lines = head[:-4].split(b"\r\n")
        try:
            method_b, target_b, version_b = lines[0].split(b" ")
            method, target, version = (method_b.decode("ascii"), target_b.decode("ascii"),
                                       version_b.decode("ascii"))
        except (ValueError, UnicodeDecodeError):
            writer.write(self._json(400, {"ok": False, "code": "bad_request"}))
            await writer.drain()
            return
        if version not in ("HTTP/1.0", "HTTP/1.1") or not target.startswith("/"):
            writer.write(self._json(400, {"ok": False, "code": "bad_request"}))
            await writer.drain()
            return
        headers = {}
        for line in lines[1:]:
            if b":" not in line:
                writer.write(self._json(400, {"ok": False, "code": "bad_request"}))
                await writer.drain()
                return
            name, value = line.split(b":", 1)
            try:
                name = name.decode("ascii").strip().lower()
                value = value.decode("latin-1").strip()
            except UnicodeDecodeError:
                writer.write(self._json(400, {"ok": False, "code": "bad_request"}))
                await writer.drain()
                return
            if not name or name in headers or len(headers) > 64:
                writer.write(self._json(400, {"ok": False, "code": "bad_request"}))
                await writer.drain()
                return
            headers[name] = value
        if "transfer-encoding" in headers:
            writer.write(self._json(400, {"ok": False, "code": "bad_request"}))
            await writer.drain()
            return
        path = target.split("?", 1)[0]
        if method == "GET":
            if path == "/story-auth":
                writer.write(self._response(301, "text/plain; charset=utf-8", b"",
                                            ["Location: /story-auth/"]))
                await writer.drain()
                return
            static = self.files.get(path)
            if static is None:
                if path == "/favicon.ico":
                    writer.write(self._response(204, "image/x-icon", b""))
                else:
                    writer.write(self._json(404, {"ok": False, "code": "not_found"}))
                await writer.drain()
                return
            body, content_type = static
            writer.write(self._response(200, content_type, body))
            await writer.drain()
            return
        if path not in ("/story-auth/api/challenge", "/story-auth/api/verify"):
            writer.write(self._json(404, {"ok": False, "code": "not_found"}))
            await writer.drain()
            return
        if method != "POST":
            writer.write(self._json(405, {"ok": False, "code": "method_not_allowed"}))
            await writer.drain()
            return
        ctype = headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if ctype != "application/json":
            writer.write(self._json(415, {"ok": False, "code": "content_type"}))
            await writer.drain()
            return
        origin = headers.get("origin")
        if origin is not None and origin != self.origin:
            writer.write(self._json(403, {"ok": False, "code": "bad_origin"}))
            await writer.drain()
            return
        length = headers.get("content-length")
        if length is None or not length.isdecimal() or len(length) > 6:
            writer.write(self._json(400, {"ok": False, "code": "bad_request"}))
            await writer.drain()
            return
        size = int(length)
        if size > MAX_BODY:
            writer.write(self._json(413, {"ok": False, "code": "too_large"}))
            await writer.drain()
            return
        body = await reader.readexactly(size) if size else b""
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            writer.write(self._json(400, {"ok": False, "code": "bad_json"}))
            await writer.drain()
            return
        if not isinstance(payload, dict):
            writer.write(self._json(400, {"ok": False, "code": "bad_json"}))
            await writer.drain()
            return
        try:
            if path.endswith("/challenge"):
                result = await self.service.issue_challenge(payload.get("token"))
            else:
                result = await self.service.verify_challenge(
                    payload.get("token"), payload.get("challenge"),
                    payload.get("srp_id"), payload.get("A"), payload.get("M1"))
            writer.write(self._json(200, result))
        except AuthError as error:
            writer.write(self._json(error.status, {"ok": False, "code": error.code, **error.data}))
        except Exception:
            writer.write(self._json(503, {"ok": False, "code": "unavailable"}))
        await writer.drain()

    async def handle(self, reader, writer):
        acquired = False
        try:
            try:
                await asyncio.wait_for(self.slots.acquire(), 2)
                acquired = True
            except TimeoutError:
                writer.write(self._json(503, {"ok": False, "code": "unavailable"}))
                await writer.drain()
                return
            try:
                async with asyncio.timeout(40):
                    await self._serve(reader, writer)
            except (TimeoutError, ConnectionError, asyncio.CancelledError, OSError):
                pass
            except Exception:
                try:
                    writer.write(self._json(500, {"ok": False, "code": "unavailable"}))
                    await writer.drain()
                except Exception:
                    pass
        finally:
            if acquired:
                self.slots.release()
            try:
                writer.close()
                await writer.wait_closed()
            except (Exception, asyncio.CancelledError):
                pass
