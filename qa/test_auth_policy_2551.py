"""Политика безопасной авторизации 2.5.5.1: без сбора пароля 2FA и без обходных путей."""
import json
import unittest
from pathlib import Path

from qa import verify_auth_limits_2551 as limits
from story_bridge import Vault, handle

ROOT = Path(__file__).resolve().parents[1]


class AuthPolicy2551(unittest.TestCase):
    def test_official_auth_limits_snapshot_passes(self):
        fixture = json.loads(limits.FIXTURE.read_text(encoding="utf-8"))
        schema = {
            "layer": fixture["sources"]["api_layer"],
            "auth_methods": fixture["auth_methods"],
            "constructors": fixture["constructors"],
            "story_methods": fixture["story_methods"],
            "webview_methods": fixture["webview_methods"],
        }
        report = limits.run_checks(schema, fixture, "offline-fixture", False, False)
        self.assertEqual(report["result"], "PASS")
        self.assertEqual(report["failed"] if "failed" in report else [
            c["name"] for c in report["checks"] if c["result"] != "PASS"], [])
        self.assertEqual(fixture["sources"]["schema_sha256"], limits.EXPECTED_SCHEMA_SHA)
        names = {m["method"]: m for m in fixture["auth_methods"]}
        self.assertNotIn("auth.exportWebTokenAuthorization", names)
        self.assertEqual([p["name"] for p in names["auth.acceptLoginToken"]["params"]], ["token"])
        self.assertEqual(names["auth.checkPassword"]["params"][0]["type"], "InputCheckPasswordSRP")
        self.assertFalse(fixture["bot_api"]["has_get_story_views"])
        self.assertEqual(fixture["bot_api"]["story_object_fields"], ["chat", "id"])

    def test_story_runtime_has_no_password_collection(self):
        files = ["story_bridge.py", "story_service.py", "ops/story_login.py", "ops/story_probe.py"]
        forbidden = ("getpass", "input(", "check_password", "send_code", "sign_in(")
        for name in files:
            text = (ROOT / name).read_text(encoding="utf-8")
            for token in forbidden:
                self.assertNotIn(token, text, f"{name}: запрещённый сбор пароля/кода: {token}")

    def test_unsafe_web_auth_files_are_absent(self):
        for name in ("story_auth.py", "story_auth.html", "story_auth.js", "story_auth.css"):
            self.assertFalse((ROOT / name).exists(), name)
        install = (ROOT / "ops" / "install_2551.sh").read_text(encoding="utf-8")
        for token in ("auth_origin", "auth_listen", "auth_cert", "story_auth"):
            self.assertNotIn(token, install)

    def test_no_web_token_or_passkey_shortcut_in_runtime(self):
        files = ["story_bridge.py", "story_service.py", "ops/story_login.py", "ops/story_probe.py"]
        forbidden = ("importWebTokenAuthorization", "web_auth_token", "finishPasskeyLogin",
                     "initPasskeyLogin", "importAuthorization", "exportAuthorization")
        for name in files:
            text = (ROOT / name).read_text(encoding="utf-8")
            for token in forbidden:
                self.assertNotIn(token, text, f"{name}: недопустимый обход 2FA: {token}")

    def test_installer_requires_qr_no_2fa_scope_and_mandatory_gates(self):
        install = (ROOT / "ops" / "install_2551.sh").read_text(encoding="utf-8")
        self.assertIn('p["story_scope"]=="qr_no_2fa_only"', install)
        for gate in ("qr_login", "qr_login_2fa", "account_isolation", "qr_expiration",
                     "authorization_cancellation", "authorization_revocation",
                     "restart_recovery", "story_delivery", "emoji_clients"):
            self.assertIn('"' + gate + '"', install, gate)
        optional = install[install.index("optional="):install.index("checks=e")]
        self.assertIn('optional={"voice_quality","digest_quality"}', optional)
        self.assertNotIn("emoji_clients", optional)

    def test_login_2fa_does_not_create_auth_request(self):
        vault = Vault(":memory:", b"a" * 32, 99)
        self.addCleanup(vault.db.close)
        messages = []

        class Store:
            stories = vault

            def say(self, owner, text):
                messages.append((owner, text))

        self.assertTrue(handle(Store(), 77, {"text": "/login_2fa"}))
        self.assertIsNone(vault.get(77))
        self.assertEqual(len(messages), 1)
        self.assertIn("отключена", messages[0][1])
        self.assertIn("Не отправляйте пароль", messages[0][1])


if __name__ == "__main__":
    unittest.main()
