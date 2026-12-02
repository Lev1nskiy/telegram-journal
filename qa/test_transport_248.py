"""Классификация ошибок личного канала без сохранения текста ответа API."""
import unittest
from types import SimpleNamespace
import httpx
from journal_transport import AsyncTelegram


class Error(Exception):
    def __init__(self, code, retry=5, category="api"):
        self.code, self.retry, self.category = code, retry, category
        super().__init__(category)


class TransportTest(unittest.IsolatedAsyncioTestCase):
    async def test_telegram_error_categories_and_retry_after(self):
        for code, description, category in (
            (403, "Forbidden: bot was blocked by the user", "bot_blocked"),
            (403, "Forbidden: user is deactivated", "private_chat_unavailable"),
            (403, "Forbidden: bot can't initiate conversation with a user", "private_chat_unavailable"),
            (403, "Forbidden: restricted", "platform_restricted"),
            (400, "Bad Request: chat not found", "private_chat_unavailable"),
            (400, "Bad Request: wrong file identifier", "invalid_attachment"),
            (400, "Bad Request: message is too long", "message_invalid"),
            (429, "Too Many Requests", "api"),
        ):
            with self.subTest(code=code, category=category):
                async def response(request):
                    return httpx.Response(code, json={"ok": False, "error_code": code,
                        "description": description + " SECRET-MUST-NOT-LEAK", "parameters": {"retry_after": 17}})
                api = AsyncTelegram("SYNTHETIC", Error, SimpleNamespace(sample=lambda *a: None), transport=httpx.MockTransport(response))
                try:
                    with self.assertRaises(Error) as raised:
                        await api.call("sendMessage", chat_id=1, text="synthetic")
                    self.assertEqual((raised.exception.code, raised.exception.category, raised.exception.retry), (code, category, 17))
                    self.assertNotIn("SECRET", str(raised.exception))
                finally:
                    await api.close()
