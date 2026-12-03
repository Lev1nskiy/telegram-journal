import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ops import release_files as release


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        self.stage, self.app, self.previous = (self.root / name for name in ("stage", "app", "previous"))
        self.stage.mkdir()
        self.app.mkdir()
        self.entries = ["journal_broadcast.py", "journal_storage.py", "russian_time.py", "ops/migrate_247.py", "ops/prepare_rollback_247.py", "journal_ui.py", "journal_renderer.py", "journal_diff.py", "memory_eligibility.py", "memory_multitask.py", "voice_asr.py", "voice_memory.py", "voice_runtime.py", "bot_22_experimental.py", "dialog_archive.py", "reply_media_probe.py", "archive_media.py",
                        "archive_search.py", "journal_memory.py", "memory_tasks.py", "journal_nlp.py", "journal_commands.py", "journal_classifier.py",
                "nlp/intent-v1.json.gz", "nlp/model-v1.sha256", "journal_accounts.py", "journal_diagnostics.py",
                        "event_inspector.py", "ops/release_files.py", "journal_runtime.py", "journal_transport.py", "journal_access.py", "ops/check_inbox.py", "ops/check_health.py"]
        self.entries += ["broadcast_audience.py", "broadcast_admin.py", "broadcast_automation.py", "deployment_events.py",
                         "release_announcements.py", "release_notes.json", "ops/migrate_248.py", "ops/prepare_rollback_248.py",
                         "ops/deployment_receipt_248.py", "ops/baseline_2_4_7.sha256"]
        for name in self.entries:
            path = self.stage / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("synthetic candidate " + name)
        self.manifest()

    def manifest(self):
        (self.stage / "SHA256SUMS").write_text("".join(
            hashlib.sha256((self.stage / name).read_bytes()).hexdigest() + "  " + name + "\n"
            for name in self.entries))

    def test_install_and_code_rollback_preserve_new_database_and_secrets(self):
        original = self.app / "bot_22_experimental.py"
        original.write_text("previous source")
        database, token = self.app / "journal-99.sqlite3", self.app / ".bot-token"
        database.write_bytes(b"synthetic existing database")
        token.write_text("SYNTHETIC_PRIVATE_TOKEN")
        release.install(self.stage, self.app, self.previous)
        self.assertEqual(release.manifest(self.app), release.manifest(self.stage))
        self.assertEqual(token.read_text(), "SYNTHETIC_PRIVATE_TOKEN")
        database.write_bytes(b"synthetic data received after update")
        release.rollback(self.app, self.previous)
        self.assertEqual(original.read_text(), "previous source")
        self.assertEqual(database.read_bytes(), b"synthetic data received after update")
        self.assertEqual(token.read_text(), "SYNTHETIC_PRIVATE_TOKEN")
        self.assertFalse((self.app / "dialog_archive.py").exists())

    def test_tampered_candidate_is_rejected_before_installation(self):
        (self.stage / "archive_media.py").write_text("tampered")
        with self.assertRaises(ValueError):
            release.install(self.stage, self.app, self.previous)
        self.assertEqual(list(self.app.iterdir()), [])
        self.assertFalse(self.previous.exists())

    def test_private_paths_and_symlink_expansion_are_rejected(self):
        for name in ("../outside", "/tmp/outside", ".bot-token", "keys/private.key", "journal-99.sqlite3"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                release.safe_path(self.app, name)
        outside = self.root / "outside"
        outside.mkdir()
        try:
            (self.app / "ops").symlink_to(outside)
        except OSError:
            # Windows requires admin privileges for symlinks; skip the symlink
            # portion of the test if it cannot be created.
            return
        with self.assertRaises(ValueError):
            release.install(self.stage, self.app, self.previous)
        self.assertEqual(list(outside.iterdir()), [])

    def test_corrupt_undo_source_cannot_half_restore_the_application(self):
        (self.app / "bot_22_experimental.py").write_text("old bot")
        (self.app / "dialog_archive.py").write_text("old archive")
        release.install(self.stage, self.app, self.previous)
        installed = (self.app / "bot_22_experimental.py").read_bytes()
        (self.previous / "dialog_archive.py").write_text("corrupt undo")
        with self.assertRaises(ValueError):
            release.rollback(self.app, self.previous)
        self.assertEqual((self.app / "bot_22_experimental.py").read_bytes(), installed)

    def test_partial_install_has_complete_undo_information(self):
        (self.app / "bot_22_experimental.py").write_text("old bot")
        (self.app / "dialog_archive.py").write_text("old archive")
        original_copy = release.atomic_copy
        calls = []

        def fail_second(source, target):
            calls.append(target)
            if len(calls) == 2:
                raise OSError("synthetic interrupted copy")
            original_copy(source, target)

        with patch.object(release, "atomic_copy", side_effect=fail_second):
            with self.assertRaises(OSError):
                release.install(self.stage, self.app, self.previous)
        self.assertTrue((self.previous / "rollback.json").exists())
        release.rollback(self.app, self.previous)
        self.assertEqual((self.app / "bot_22_experimental.py").read_text(), "old bot")
        self.assertEqual((self.app / "dialog_archive.py").read_text(), "old archive")


if __name__ == "__main__":
    unittest.main()
