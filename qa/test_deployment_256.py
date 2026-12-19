"""Regression tests for 2.5.6 deployment receipt and operational script compatibility."""
from contextlib import ExitStack, closing
import hashlib
import json
import sqlite3
import stat
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat

import bot_22_experimental as bot
from deployment_events import verify_envelope
from ops import deployment_receipt_2511 as receipt
from ops import prepare_rollback_2511
from release_announcements import validate_notes

ROOT = Path(__file__).resolve().parents[1]
COMMIT = "a" * 40


class DeploymentReceipt256Test(unittest.TestCase):
    def test_current_release_version_supported_by_receipt_and_notes(self):
        self.assertEqual(bot.VERSION, "2.5.8.1 RC")
        self.assertEqual(receipt.release_runtime(bot.VERSION), "/opt/journal-runtime-2.5.8.1/bin/python")
        self.assertIn("2.5.8 RC", receipt.SUPPORTED_VERSIONS)
        self.assertEqual(receipt.release_runtime("2.5.8 RC"), "/opt/journal-runtime-2.5.8/bin/python")
        self.assertIn("2.5.7.1 RC", receipt.SUPPORTED_VERSIONS)
        self.assertIn("2.5.7 RC", receipt.SUPPORTED_VERSIONS)
        for legacy in ("2.5.2 RC", "2.5.3 RC", "2.5.4 RC", "2.5.5 RC", "2.5.5.1 RC", "2.5.5.2 RC", "2.5.6 RC", "2.5.6.1 RC", "2.5.6.2 RC"):
            self.assertIn(legacy, receipt.SUPPORTED_VERSIONS)
        self.assertEqual(receipt.release_runtime("2.5.7.1 RC"), "/opt/journal-runtime-2.5.7.1/bin/python")
        self.assertEqual(receipt.release_runtime("2.5.7 RC"), "/opt/journal-runtime-2.5.7/bin/python")
        self.assertEqual(receipt.release_runtime("2.5.6.2 RC"), "/opt/journal-runtime-2.5.6.2/bin/python")
        self.assertEqual(receipt.release_runtime("2.5.6.1 RC"), "/opt/journal-runtime-2.5.6.1/bin/python")
        self.assertEqual(receipt.release_runtime("2.5.6 RC"), "/opt/journal-runtime-2.5.6/bin/python")
        notes = json.loads((ROOT / "release_notes.json").read_text(encoding="utf-8"))
        self.assertEqual(validate_notes(notes)["version"], bot.VERSION)

    def test_rollback_baseline_accepts_previous_production_version(self):
        with tempfile.TemporaryDirectory() as folder:
            app = Path(folder)
            with closing(sqlite3.connect(app / "journal-99.sqlite3")) as db:
                with db:
                    db.execute("CREATE TABLE state(k TEXT PRIMARY KEY, v BLOB)")
            for previous in ("2.5.5.2 RC", "2.5.6 RC", "2.5.6.1 RC", "2.5.6.2 RC", "2.5.7 RC", "2.5.7.1 RC", "2.5.8 RC"):
                result = prepare_rollback_2511.prepare(app, previous)
                self.assertIsInstance(result, tuple)
            with self.assertRaises(ValueError):
                prepare_rollback_2511.prepare(app, "9.9.9 RC")

    @staticmethod
    def _fake_write(path, data, mode=0o644):
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

    @staticmethod
    def _create_key(key_path):
        key_path.parent.mkdir(parents=True, exist_ok=True)
        private = Ed25519PrivateKey.generate()
        key_path.write_bytes(private.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption()))
        return private.public_key()

    def test_create_receipt_for_2_5_6_in_isolated_temp_directory(self):
        """Reproduces the missing-2.5.6-whitelist defect and verifies a signed test receipt."""
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            app = ROOT
            directory = base / "receipts"
            key_path = base / "keys" / "deployment.key"
            expected_runtime = receipt.release_runtime(bot.VERSION)
            props = {
                "ActiveState": "active",
                "User": "journal",
                "WorkingDirectory": str(app),
                "ExecStart": "{ path=" + expected_runtime + " ; argv[]=" + expected_runtime + " " + str(app / "bot_22_experimental.py") + " ; ignore_errors=no }",
                "Description": "Telegram Journal " + bot.VERSION,
                "MainPID": "424242",
            }
            def fake_systemd(unit, prop):
                return props[prop]
            fake_model = types.ModuleType("search_model")
            fake_model.default_encoder = lambda: types.SimpleNamespace(encode=lambda *args, **kwargs: None)
            notes_sha = hashlib.sha256((app / "release_notes.json").read_bytes()).hexdigest()
            entries = {"SHA256SUMS": "b" * 64, "release_notes.json": notes_sha}
            self._create_key(key_path)
            patches = [
                patch.object(receipt, "root_path", lambda *args, **kwargs: None),
                patch.object(receipt, "manifest", lambda root: entries),
                patch.object(receipt, "write_atomic", side_effect=self._fake_write),
                patch.object(receipt, "protected_read", lambda path, maximum=65536: Path(path).read_bytes()),
                patch.object(receipt, "check", return_value=0),
                patch.object(receipt, "systemd", side_effect=fake_systemd),
                patch.object(receipt, "process_arguments", return_value=[
                    expected_runtime.encode(), str(app / "bot_22_experimental.py").encode(), b""]),
                patch.object(receipt, "verify_encrypted_backup", lambda path: None),
                patch.object(receipt.Path, "lstat", return_value=types.SimpleNamespace(st_mode=stat.S_IFREG | 0o600)),
                patch.object(receipt.os, "geteuid", return_value=0, create=True),
                patch.dict(sys.modules, {"search_model": fake_model}),
            ]
            with ExitStack() as stack:
                for item in patches:
                    stack.enter_context(item)
                ident = receipt.create_receipt(
                    app, base / "synthetic-backup.tar.gz.age", COMMIT, "2.5.5.2 RC",
                    environment="test", enabled=False, directory=directory, key_path=key_path,
                )
            identity = json.loads((directory / "installed.json").read_bytes())
            events = sorted(directory.glob("event-*.json"))
            self.assertEqual(len(events), 1)
            envelope = json.loads(events[0].read_bytes())
            public = (directory / "deployment.pub").read_bytes()
            verified = verify_envelope(envelope, public, identity, bot.VERSION, environment="test")
            self.assertEqual(identity["release_version"], bot.VERSION)
            self.assertEqual(identity["release_commit"], COMMIT)
            self.assertEqual(identity["environment"], "test")
            self.assertEqual(identity["manifest_sha256"], "b" * 64)
            self.assertEqual(verified.data["deployment_id"], ident)
            self.assertEqual(verified.data["previous_version"], "2.5.5.2 RC")
            self.assertFalse(verified.data["announcement_enabled"])
            self.assertTrue(all(verified.data[key] is True for key in (
                "manifest_verified", "health_verified", "backup_verified")))
            self.assertTrue(directory.is_relative_to(base))

    def test_unsupported_version_is_rejected_before_receipt_files(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            app = base / "app"
            app.mkdir()
            (app / "bot_22_experimental.py").write_text('VERSION = "9.9.9 RC"\n', encoding="utf-8")
            directory = base / "receipts"
            fake_model = types.ModuleType("search_model")
            fake_model.default_encoder = lambda: types.SimpleNamespace(encode=lambda *args, **kwargs: None)
            entries = {"SHA256SUMS": "b" * 64, "release_notes.json": "c" * 64}
            with ExitStack() as stack:
                for item in [
                    patch.object(receipt, "root_path", lambda *args, **kwargs: None),
                    patch.object(receipt, "manifest", lambda root: entries),
                    patch.object(receipt.os, "geteuid", return_value=0, create=True),
                    patch.dict(sys.modules, {"search_model": fake_model}),
                ]:
                    stack.enter_context(item)
                with self.assertRaisesRegex(ValueError, "не поддерживается"):
                    receipt.create_receipt(
                        app, base / "synthetic-backup.tar.gz.age", COMMIT, "2.5.5.2 RC",
                        environment="test", enabled=False, directory=directory, key_path=base / "keys" / "deployment.key",
                    )
            self.assertFalse(directory.exists())


if __name__ == "__main__":
    unittest.main()
