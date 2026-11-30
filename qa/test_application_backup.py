import io
import sqlite3
import subprocess
import tarfile
import tempfile
import unittest
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import patch

from cryptography.fernet import Fernet, InvalidToken

from ops import backup_application as backup


class BackupTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)

    def test_wal_snapshot_excludes_uncommitted_changes_and_checks_integrity(self):
        source = self.root / "live.sqlite3"
        db = sqlite3.connect(source)
        self.addCleanup(db.close)
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE records(value TEXT)")
        db.execute("INSERT INTO records VALUES ('committed')")
        db.commit()
        db.execute("INSERT INTO records VALUES ('uncommitted')")
        target = self.root / "snapshot.sqlite3"
        backup.snapshot(source, target)
        with sqlite3.connect(target) as restored:
            self.assertEqual(restored.execute("SELECT value FROM records").fetchall(), [("committed",)])
            self.assertEqual(restored.execute("PRAGMA integrity_check").fetchone()[0], "ok")

    def test_original_key_validates_records_and_wrong_key_is_rejected(self):
        database = self.root / "snapshot.sqlite3"
        key = Fernet.generate_key()
        keyfile = self.root / "key"
        keyfile.write_bytes(key)
        with sqlite3.connect(database) as db:
            db.execute("CREATE TABLE state(v BLOB)")
            db.execute("INSERT INTO state VALUES (?)", (Fernet(key).encrypt(b'"synthetic"'),))
        self.assertEqual(backup.verify_key(database, keyfile), 1)
        keyfile.write_bytes(Fernet.generate_key())
        with self.assertRaises(InvalidToken):
            backup.verify_key(database, keyfile)
        self.assertEqual(database.exists(), True)

    def test_encryption_pipe_contains_snapshot_key_and_configuration_not_live_wal(self):
        app = self.root / "app"
        app.mkdir()
        (app / "journal-99.sqlite3").write_bytes(b"live database")
        (app / "journal-99.sqlite3-wal").write_bytes(b"live wal")
        (app / ".bot-token").write_text("SYNTHETIC_TOKEN")
        (app / "bot_22_experimental.py").write_text("print('test')")
        (app / ".venv").mkdir()
        (app / ".venv" / "ignored").write_text("dependency binary")
        snapshot = self.root / "snapshot.sqlite3"
        snapshot.write_bytes(b"verified snapshot")
        key = self.root / "99.key"
        key.write_bytes(b"SYNTHETIC_KEY")
        accounts = app / "accounts-99"
        accounts.mkdir()
        profile = accounts / "journal-99-11.sqlite3"
        profile.write_bytes(b"live account database")
        profile.with_suffix(".sqlite3-wal").write_bytes(b"live account wal")
        profile_snapshot = self.root / "account-snapshot.sqlite3"
        profile_snapshot.write_bytes(b"verified account snapshot")
        profile_key = self.root / "99-11.key"
        profile_key.write_bytes(b"SYNTHETIC_ACCOUNT_KEY")
        unit = self.root / "telegram-journal.service"
        unit.write_text("synthetic unit")
        captured = []

        class Pipe(io.BytesIO):
            def close(self):
                captured.append(self.getvalue())
                super().close()

        class Process:
            stdin = Pipe()
            def wait(self, timeout=None):
                return 0
            def poll(self):
                return 0

        destination = self.root / "encrypted.age"
        with patch.object(backup.shutil, "which", return_value="/usr/bin/age"), \
                patch.object(backup.subprocess, "Popen", return_value=Process()) as opened:
            auxiliary=app / "voice-control.sqlite3"
            auxiliary.write_bytes(b"live quota")
            quota_snapshot=self.root / "quota-snapshot.sqlite3"
            quota_snapshot.write_bytes(b"consistent quota snapshot")
            pairs = [(app / "journal-99.sqlite3", snapshot, key), (profile, profile_snapshot, profile_key), (auxiliary,quota_snapshot,None)]
            backup.encrypt_bundle(app, pairs, [unit],
                                  destination, "age1synthetic", {"test": True})
        self.assertEqual(opened.call_args.args[0],
                         ["/usr/bin/age", "-r", "age1synthetic", "-o", str(destination)])
        with tarfile.open(fileobj=io.BytesIO(captured[0]), mode="r:gz") as archived:
            self.assertEqual(archived.extractfile("app/journal-99.sqlite3").read(), b"verified snapshot")
            self.assertEqual(archived.extractfile("keys/99.key").read(), b"SYNTHETIC_KEY")
            self.assertEqual(archived.extractfile("app/.bot-token").read(), b"SYNTHETIC_TOKEN")
            self.assertNotIn("app/journal-99.sqlite3-wal", archived.getnames())
            self.assertEqual(archived.extractfile("app/accounts-99/journal-99-11.sqlite3").read(),
                             b"verified account snapshot")
            self.assertEqual(archived.extractfile("keys/99-11.key").read(), b"SYNTHETIC_ACCOUNT_KEY")
            self.assertNotIn("app/accounts-99/journal-99-11.sqlite3-wal", archived.getnames())
            self.assertNotIn("app/.venv/ignored", archived.getnames())
            self.assertEqual(archived.extractfile("app/voice-control.sqlite3").read(),b"consistent quota snapshot")
            self.assertNotIn("keys/voice-control.key",archived.getnames())
            self.assertIn("backup-metadata.json", archived.getnames())

    def test_failed_encryption_removes_partial_and_preserves_source(self):
        app = self.root / "app"
        app.mkdir()
        source = app / "source.txt"
        source.write_text("untouched")
        partial = self.root / "partial.age"
        partial.write_bytes(b"invalid partial")

        class Process:
            stdin = io.BytesIO()
            def wait(self, timeout=None):
                return 1
            def poll(self):
                return 1

        with patch.object(backup.shutil, "which", return_value="/usr/bin/age"), \
                patch.object(backup.subprocess, "Popen", return_value=Process()):
            with self.assertRaises(backup.BackupError):
                backup.encrypt_bundle(app, [], [], partial, "age1synthetic", {})
        self.assertFalse(partial.exists())
        self.assertEqual(source.read_text(), "untouched")

    def test_symlink_cannot_expand_backup_scope(self):
        app = self.root / "app"
        app.mkdir()
        (self.root / "outside").write_text("outside")
        (app / "escape").symlink_to(self.root / "outside")

        class Process:
            stdin = io.BytesIO()
            def wait(self, timeout=None):
                return 0
            def poll(self):
                return 0

        with patch.object(backup.shutil, "which", return_value="/usr/bin/age"), \
                patch.object(backup.subprocess, "Popen", return_value=Process()):
            with self.assertRaises(backup.BackupError):
                backup.encrypt_bundle(app, [], [], self.root / "partial.age", "age1synthetic", {})

    def test_service_context_selects_only_required_credentials_and_configuration(self):
        app = self.root / "app"
        app.mkdir()
        unit, envfile = self.root / "unit.service", self.root / "unit.env"
        unit.write_text("synthetic unit")
        envfile.write_text("synthetic environment")
        output = (f"MainPID=123\nWorkingDirectory={app}\nFragmentPath={unit}\n"
                  f"EnvironmentFiles={envfile} (ignore_errors=no)\nDropInPaths=\n")
        selected = b"HOME=/synthetic/home\0BOT_TOKEN=synthetic-token\0UNRELATED_SECRET=not-for-backup\0"
        with patch.object(backup.subprocess, "run", return_value=SimpleNamespace(stdout=output)), \
                patch.object(Path, "read_bytes", return_value=selected):
            environment, paths = backup.service_context("telegram-journal.service", app)
        self.assertEqual(environment, {"HOME": "/synthetic/home", "BOT_TOKEN": "synthetic-token"})
        self.assertEqual(paths, [unit, envfile])
        self.assertNotIn("UNRELATED_SECRET", environment)

    def test_different_service_directory_is_rejected_before_reading_credentials(self):
        output = "MainPID=123\nWorkingDirectory=/unrelated/app\n"
        with patch.object(backup.subprocess, "run", return_value=SimpleNamespace(stdout=output)), \
                patch.object(Path, "read_bytes") as read:
            with self.assertRaises(backup.BackupError):
                backup.service_context("telegram-journal.service", self.root)
        read.assert_not_called()


if __name__ == "__main__":
    unittest.main()
