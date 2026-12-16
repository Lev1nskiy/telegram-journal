"""Политика безопасной авторизации 2.5.5.1: без сбора пароля 2FA и без обходных путей."""
import hashlib
import json
import shutil
import subprocess
import tempfile
import time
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

    def test_controlled_install_accepts_only_pending_live_qa(self):
        install = (ROOT / "ops" / "install_2551.sh").read_text(encoding="utf-8")
        start = install.index('pending={"qr_login"')
        start = install.rindex("import json,sys,re,time,hashlib,zipfile,pathlib", 0, start)
        end = install.index("source=base/", start)
        block = install[start:end]
        mandatory = {"regression", "memory", "lifecycle", "manifest", "security",
                     "qr_login", "qr_login_2fa", "account_isolation", "qr_expiration",
                     "authorization_cancellation", "authorization_revocation",
                     "restart_recovery", "story_live", "story_delivery", "emoji_clients",
                     "backup", "restore", "migration", "rollback", "reinstall"}
        pending = {"qr_login", "qr_login_2fa", "account_isolation", "qr_expiration",
                   "authorization_cancellation", "authorization_revocation",
                   "restart_recovery", "story_live", "story_delivery", "emoji_clients"}
        optional = {"voice_quality", "digest_quality"}
        commit = "a" * 40
        baseline = "b" * 40
        manifest = "c" * 64
        now = time.time()

        def check(policy_changes=None, evidence_changes=None):
            checks = dict.fromkeys(mandatory, "PASS")
            checks.update(dict.fromkeys(pending, "NOT_VERIFIED"))
            checks.update(dict.fromkeys(optional, "NOT_VERIFIED"))
            checks.update(evidence_changes or {})
            evidence = {"commit": commit, "baseline": baseline, "manifest_sha256": manifest,
                        "story_scope": "qr_no_2fa_only",
                        "checks": checks, "deferred_noncritical": sorted(optional),
                        "source_sha256": "d" * 64}
            policy = {"baseline": baseline, "commit": commit, "manifest_sha256": manifest,
                      "status": "CONTROLLED_INSTALL_2551", "mode": "install_then_live_qa",
                      "story_enabled": True, "story_scope": "qr_no_2fa_only",
                      "memory_gate": "PASS", "linux_qa": "PASS",
                      "rollback_on_failure": True, "no_announcement": True,
                      "expires_at": now + 7200, "live_qa_deadline": now + 3600,
                      "pending_live_qa": sorted(pending),
                      "deferred_noncritical": sorted(optional)}
            policy.update(policy_changes or {})
            with tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                raw = json.dumps(evidence).encode()
                (root / "evidence.json").write_bytes(raw)
                policy["evidence_sha256"] = hashlib.sha256(raw).hexdigest()
                path = root / "policy.json"
                path.write_text(json.dumps(policy), encoding="utf-8")
                argv = ["installer", str(path), baseline, str(root), str(root)]
                namespace = {"__builtins__": __builtins__, "sys": __import__("sys")}
                namespace["sys"].argv = argv
                try:
                    exec(compile(block, "<controlled-policy>", "exec"), namespace)
                finally:
                    namespace["sys"].argv = [argv[0]]
            return True

        check()
        for changes in ({"qr_login": "PASS"}, {"regression": "NOT_VERIFIED"},
                        {"emoji_clients": "FAIL"}):
            with self.assertRaises(SystemExit):
                check(evidence_changes=changes)
        for changes in ({"rollback_on_failure": False},
                        {"live_qa_deadline": now - 1},
                        {"pending_live_qa": sorted(pending - {"emoji_clients"})}):
            with self.assertRaises(SystemExit):
                check(policy_changes=changes)

    def test_rollback_accepts_baseline_receipt_of_interrupted_install(self):
        install = (ROOT / "ops" / "install_2551.sh").read_text(encoding="utf-8")
        start = install.index("rollback_guard() {")
        end = install.index("\n}\n", start) + 3
        body = install[start:end]
        bash = shutil.which("bash")
        fallback = Path(r"C:\Program Files\Git\bin\bash.exe")
        if not bash and fallback.is_file():
            bash = str(fallback)
        if not bash:
            self.skipTest("bash недоступен")
        script = "set -euo pipefail\n" + body + r'''
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
printf '%s\n' new > "$work/commit"
printf '%s\n' sha > "$work/manifest"
baseline=base
original=orig
identity() { [[ "$1:$2" == "$RECEIPT" ]]; }
run_case() {
    local receipt=$1 expected=$2
    RECEIPT=$receipt
    if rollback_guard; then local result=pass; else local result=fail; fi
    [[ $result == "$expected" ]] || { echo "FAIL $receipt $result"; exit 1; }
}
run_case new:sha pass
run_case base:orig pass
run_case other:sha fail
echo ROLLBACK_GUARD_PASS
'''
        result = subprocess.run([bash, "-c", script], text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("ROLLBACK_GUARD_PASS", result.stdout)
        self.assertIn(
            '    rollback_guard\n    validate "$app" "$(cat "$work/manifest")"\n    restore',
            install,
        )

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
