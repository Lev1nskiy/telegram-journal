"""Регрессии безопасной пользовательской авторизации Story Insights с 2FA."""
import asyncio
import json
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock

from story_bridge import Vault
from story_service import Service, AUTH_TTL, AUTH_ATTEMPTS, queue
from telethon import errors, functions, types
from telethon import password as pwd_mod


def password_info():
    prime = next(bytes(c) for c in pwd_mod.check_prime_and_good.__code__.co_consts
                 if isinstance(c, tuple) and len(c) == 256 and all(isinstance(x, int) for x in c))
    algo = types.PasswordKdfAlgoSHA256SHA256PBKDF2HMACSHA512iter100000SHA256ModPow(
        salt1=b"1" * 16, salt2=b"2" * 16, g=3, p=prime)
    secure = types.SecurePasswordKdfAlgoPBKDF2HMACSHA512iter100000(salt=b"3" * 16)
    p = int.from_bytes(prime, "big")
    B = pow(3, 123456789, p).to_bytes(256, "big")
    return types.account.Password(
        new_algo=algo, new_secure_algo=secure, secure_random=b"4" * 32,
        has_password=True, current_algo=algo, srp_B=B, srp_id=1234567890123456789,
        hint="Подсказка Telegram")


class DbContext:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class FakeStore:
    def __init__(self):
        self.owner = 11
        self.said = []
        self.db = DbContext()

    def get(self, key=None, *args):
        if key == "owner":
            return self.owner
        return None

    def say(self, owner, text):
        self.said.append((owner, text))

    def send(self, *args, **kwargs):
        raise AssertionError("unexpected notification")


class FakeApi:
    def __init__(self):
        self.calls = []

    async def call(self, method, **kwargs):
        self.calls.append((method, kwargs))
        if method in ("sendPhoto", "sendMessage"):
            return {"message_id": 20 + len(self.calls)}
        if method == "deleteMessage":
            return True
        raise AssertionError(method)


class FakeClient:
    def __init__(self, *, owner=11, session="pending-session", password=None,
                 qr_error=None, check_error=None, wrong_user=False):
        self.owner = owner
        self.session_value = session
        self.password = password or password_info()
        self.qr_error = qr_error
        self.check_error = check_error
        self.wrong_user = wrong_user
        self.connected = False
        self.authorized = False
        self.logout_calls = 0
        self.session = NS(save=lambda: self.session_value)

    async def connect(self):
        self.connected = True

    async def disconnect(self):
        self.connected = False

    def is_connected(self):
        return self.connected

    async def is_user_authorized(self):
        return self.authorized

    async def log_out(self):
        self.logout_calls += 1
        self.connected = False
        return True

    async def qr_login(self):
        async def wait():
            if self.qr_error:
                raise self.qr_error
            return NS(id=self.owner, bot=False)
        return NS(url="tg://login?token=synthetic", wait=wait)

    async def __call__(self, request):
        if isinstance(request, functions.account.GetPasswordRequest):
            return self.password
        if isinstance(request, functions.auth.CheckPasswordRequest):
            if self.check_error:
                raise self.check_error
            user = types.User(33 if self.wrong_user else self.owner, first_name="Тест")
            return types.auth.Authorization(user=user)
        raise AssertionError(type(request))


class AuthBase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "profiles.sqlite"
        self.vault = Vault(self.path, b"k" * 32, 99)
        self.addCleanup(self.vault.db.close)
        self.store = FakeStore()
        self.api = FakeApi()
        self.account = NS(store=self.store)
        self.clients = []
        self.client_factory = lambda data: FakeClient(owner=data["owner"], session=data.get("session") or "pending-session")
        self.fake_client = None
        async def profile(owner, op, *args):
            return op(self.account, *args)
        self.runtime = NS(profile_work=profile, api=NS(call=self.api.call))
        self.service = self.make_service()

    def make_service(self, vault=None, origin="https://journal.test", listen="127.0.0.1:0"):
        service = Service(self.runtime, vault or self.vault, 1, "fake",
                          auth_origin=origin, auth_listen=listen)
        service.client = self.make_client
        return service

    def make_client(self, data):
        client = self.client_factory(data)
        self.clients.append(client)
        return client

    async def asyncTearDown(self):
        await self.service.close_auth()

    def pending(self, owner=11, session="pending-session", token=None, **extra):
        token = token or ("A" * 43)
        data = dict(owner=owner, epoch="e" * 32, mode="2fa", session=session,
                    until=time.time() + AUTH_TTL, token_hash=self.vault.token_hash(token),
                    attempts=0, auth_msg=77)
        data.update(extra)
        self.vault.put(data, delay=AUTH_TTL)
        return data, token

    def test_token_and_vault_are_opaque(self):
        data, token = self.pending()
        self.assertNotIn(token.encode(), self.path.read_bytes())
        self.assertNotIn(b"pending-session", self.path.read_bytes())
        found = self.vault.find_token(self.vault.token_hash(token))
        self.assertEqual(found["owner"], 11)
        self.assertIsNone(self.vault.find_token("0" * 64))
        with self.assertRaises(ValueError):
            self.vault.token_hash("short")

    async def test_qr_2fa_sends_secure_link_and_no_password(self):
        self.client_factory = lambda data: FakeClient(owner=data["owner"], session="pending-session",
                                                       qr_error=errors.SessionPasswordNeededError(None))
        self.vault.authorize(11)
        data = self.vault.get(11)
        await self.service.process(data)
        state = self.vault.get(11)
        self.assertEqual(state["mode"], "2fa")
        self.assertEqual(state["session"], "pending-session")
        self.assertNotIn("password", state)
        sent = [call for call in self.api.calls if call[0] == "sendMessage"]
        self.assertEqual(len(sent), 1)
        text = sent[0][1]["text"]
        self.assertIn("защищённую страницу", text)
        self.assertNotIn("терминал", text.lower())
        button = sent[0][1]["reply_markup"]["inline_keyboard"][0][0]
        self.assertTrue(button["url"].startswith("https://journal.test/story-auth/#"))
        token = button["url"].rsplit("#", 1)[1]
        self.assertEqual(state["token_hash"], self.vault.token_hash(token))
        # QR-фото удаляется, ожидающий сеанс не завершается.
        self.assertIn("deleteMessage", [c[0] for c in self.api.calls])
        self.assertFalse(any(c.logout_calls for c in self.clients))

    async def test_challenge_verify_and_automatic_watch(self):
        data, token = self.pending()
        self.service.client = lambda _: FakeClient(owner=11, session="new-session")
        challenge = await self.service.issue_challenge(token)
        self.assertEqual(challenge["srp"]["srp_id"], "1234567890123456789")
        self.assertNotIn("session", json.dumps(challenge).lower())
        proof = await self.service.verify_challenge(
            token, challenge["challenge"], challenge["srp"]["srp_id"],
            "01" * 256, "02" * 32)
        self.assertTrue(proof["ok"])
        state = self.vault.get(11)
        self.assertEqual(state["mode"], "watch")
        self.assertEqual(state["session"], "new-session")
        self.assertNotIn("token_hash", state)
        self.assertTrue(any("Вход подтверждён" in text for _, text in self.store.said))
        self.assertIn("deleteMessage", [c[0] for c in self.api.calls])
        # Повторное использование доказательства/запроса запрещено.
        with self.assertRaises(Exception) as caught:
            await self.service.verify_challenge(token, challenge["challenge"], challenge["srp"]["srp_id"],
                                                "01" * 256, "02" * 32)
        self.assertEqual(getattr(caught.exception, "code", None), "challenge_expired")

    async def test_wrong_password_retry_and_attempt_limit(self):
        data, token = self.pending()
        self.service.client = lambda _: FakeClient(owner=11, check_error=errors.PasswordHashInvalidError(None))
        for attempt in range(1, AUTH_ATTEMPTS):
            challenge = await self.service.issue_challenge(token)
            with self.assertRaises(Exception) as caught:
                await self.service.verify_challenge(token, challenge["challenge"], challenge["srp"]["srp_id"],
                                                    "01" * 256, "02" * 32)
            self.assertEqual(caught.exception.code, "invalid_password")
            self.assertEqual(caught.exception.data["attempts_left"], AUTH_ATTEMPTS - attempt)
        challenge = await self.service.issue_challenge(token)
        with self.assertRaises(Exception) as caught:
            await self.service.verify_challenge(token, challenge["challenge"], challenge["srp"]["srp_id"],
                                                "01" * 256, "02" * 32)
        self.assertEqual(caught.exception.code, "too_many_attempts")
        self.assertIsNone(self.vault.get(11))
        self.assertTrue(any("исчерпаны" in text for _, text in self.store.said))

    async def test_wrong_account_rejected_and_cleaned(self):
        data, token = self.pending()
        created = []
        def factory(_):
            client = FakeClient(owner=11, session="other-session", wrong_user=True)
            created.append(client)
            return client
        self.service.client = factory
        challenge = await self.service.issue_challenge(token)
        with self.assertRaises(Exception) as caught:
            await self.service.verify_challenge(token, challenge["challenge"], challenge["srp"]["srp_id"],
                                                "01" * 256, "02" * 32)
        self.assertEqual(caught.exception.code, "wrong_account")
        self.assertIsNone(self.vault.get(11))
        self.assertGreaterEqual(created[-1].logout_calls, 1)
        self.assertTrue(any("не совпал" in text.lower() for _, text in self.store.said))

    async def test_cancel_during_2fa_removes_link_and_session(self):
        data, token = self.pending()
        self.vault.authorize(11, revoke=True)
        self.assertEqual(self.vault.get(11)["mode"], "revoke")
        await self.service.process(self.vault.get(11))
        self.assertIsNone(self.vault.get(11))
        self.assertIn("deleteMessage", [c[0] for c in self.api.calls])
        with self.assertRaises(Exception) as caught:
            await self.service.issue_challenge(token)
        self.assertEqual(caught.exception.code, "expired")

    async def test_expiry_cleans_pending_state(self):
        data, token = self.pending(until=time.time() - 1)
        data["auth_msg"] = 77
        # due must be in the past for the worker to pick the expired attempt
        self.vault.put(data, delay=0)
        await self.service.process(self.vault.get(11))
        self.assertIsNone(self.vault.get(11))
        self.assertIn("deleteMessage", [c[0] for c in self.api.calls])
        self.assertTrue(any("истёк" in text.lower() for _, text in self.store.said))

    async def test_concurrent_two_profiles_isolated_and_restart(self):
        first, token1 = self.pending(owner=11, session="session-11", token="A" * 43)
        second, token2 = self.pending(owner=22, session="session-22", token="B" * 43)
        second["epoch"] = "f" * 32
        self.vault.put(second, delay=AUTH_TTL)
        def factory(data):
            if data["owner"] == 11:
                return FakeClient(owner=11, session="new-11")
            return FakeClient(owner=22, session="new-22")
        self.service.client = factory
        self.store.owner = 11
        ch1 = await self.service.issue_challenge(token1)
        self.store.owner = 22
        ch2 = await self.service.issue_challenge(token2)
        # Подмена профиля/запроса не проходит.
        self.store.owner = 11
        with self.assertRaises(Exception) as caught:
            await self.service.verify_challenge(token1, ch2["challenge"], ch2["srp"]["srp_id"],
                                                "01" * 256, "02" * 32)
        self.assertEqual(caught.exception.code, "expired")
        # Новый экземпляр сервиса после перезапуска видит зашифрованное состояние.
        reopened = Vault(self.path, b"k" * 32, 99)
        self.addCleanup(reopened.db.close)
        self.service = self.make_service(vault=reopened)
        self.service.client = factory
        self.store.owner = 11
        ch1 = await self.service.issue_challenge(token1)
        self.assertTrue((await self.service.verify_challenge(token1, ch1["challenge"], ch1["srp"]["srp_id"],
                                                            "01" * 256, "02" * 32))["ok"])
        self.store.owner = 22
        ch2 = await self.service.issue_challenge(token2)
        self.assertTrue((await self.service.verify_challenge(token2, ch2["challenge"], ch2["srp"]["srp_id"],
                                                            "01" * 256, "02" * 32))["ok"])
        self.assertEqual(self.vault.get(11)["session"], "new-11")
        self.assertEqual(self.vault.get(22)["session"], "new-22")
        self.assertEqual(self.vault.get(11)["owner"], 11)
        self.assertEqual(self.vault.get(22)["owner"], 22)

    async def test_http_page_and_api_are_bounded_and_tokenless(self):
        from story_auth import AuthServer
        data, token = self.pending()
        self.service.client = lambda _: FakeClient(owner=11)
        await self.service.start_auth()
        self.assertIsNotNone(self.service.auth_server)
        port = self.service.auth_server.bound_port
        import urllib.request
        async def fetch(path, method="GET", body=None, headers=None):
            request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=body,
                                             headers=headers or {}, method=method)
            def run():
                try:
                    with urllib.request.urlopen(request, timeout=5) as response:
                        return response.status, response.headers, response.read()
                except urllib.error.HTTPError as error:
                    return error.code, error.headers, error.read()
            return await asyncio.to_thread(run)
        status, headers, body = await fetch("/story-auth/")
        self.assertEqual(status, 200)
        self.assertIn(b"Journal", body)
        self.assertIn("no-store", headers.get("Cache-Control", ""))
        self.assertIn("frame-ancestors 'none'", headers.get("Content-Security-Policy", ""))
        status, _, body = await fetch("/story-auth/app.js")
        self.assertEqual(status, 200)
        self.assertIn(b"computeProof", body)
        # Токен не попадает в URL запроса и логи сервера.
        status, headers, body = await fetch("/story-auth/api/challenge", "POST",
            json.dumps({"token": token}).encode(), {"Content-Type": "application/json"})
        self.assertEqual(status, 200)
        parsed = json.loads(body)
        self.assertTrue(parsed["ok"])
        self.assertNotIn(token.encode(), body)
        status, _, _ = await fetch("/story-auth/api/challenge", "POST",
            json.dumps({"token": token}).encode(),
            {"Content-Type": "application/json", "Origin": "https://evil.test"})
        self.assertEqual(status, 403)
        status, _, _ = await fetch("/story-auth/api/challenge", "POST",
            b"x" * (9 * 1024), {"Content-Type": "application/json"})
        self.assertEqual(status, 413)
        status, _, _ = await fetch("/story-auth/api/challenge", "POST",
            json.dumps({"token": token}).encode(), {"Content-Type": "text/plain"})
        self.assertEqual(status, 415)


class SeleniumNotRequiredVector(unittest.IsolatedAsyncioTestCase):
    async def test_js_srp_matches_telethon_proof(self):
        import shutil, subprocess
        if not shutil.which("node"):
            self.skipTest("node недоступен")
        password = password_info()
        algo = password.current_algo
        password_text = "Test-pass-123!"
        x = int.from_bytes(pwd_mod.compute_hash(algo, password_text), "big")
        p = int.from_bytes(algo.p, "big")
        gx = pow(algo.g, x, p)
        k = int.from_bytes(pwd_mod.sha256(pwd_mod.num_bytes_for_hash(algo.p),
                                          pwd_mod.big_num_for_hash(algo.g)), "big")
        B = (k * gx + pow(algo.g, 987654321, p)) % p
        request = NS(current_algo=algo, srp_B=B.to_bytes(256, "big"), srp_id=password.srp_id)
        captured = []
        original = pwd_mod.os.urandom
        def fake(n):
            value = original(n)
            captured.append(value)
            return value
        pwd_mod.os.urandom = fake
        try:
            expected = pwd_mod.compute_check(request, password_text)
        finally:
            pwd_mod.os.urandom = original
        params = dict(p=algo.p.hex(), g=algo.g, salt1=algo.salt1.hex(),
                      salt2=algo.salt2.hex(), B=request.srp_B.hex(), srp_id=str(request.srp_id))
        script = """
const mod = require(process.argv[2]);
const data = JSON.parse(process.argv[3]);
const aBytes = Buffer.from(data.a_hex, 'hex');
mod.computeProof(data.params, data.password, () => new Uint8Array(aBytes)).then(
  result => console.log(JSON.stringify(result)),
  error => { console.error(error); process.exit(1); });
"""
        temp = tempfile.NamedTemporaryFile("w", suffix=".js", delete=False)
        temp.write(script); temp.close()
        self.addCleanup(lambda: Path(temp.name).unlink(missing_ok=True))
        payload = json.dumps(dict(params=params, password=password_text, a_hex=captured[-1].hex()))
        result = subprocess.run(["node", temp.name, str(Path("story_auth.js").resolve()), payload],
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        got = json.loads(result.stdout)
        self.assertEqual(got, {"srp_id": str(expected.srp_id),
                               "A": expected.A.hex(), "M1": expected.M1.hex()})
