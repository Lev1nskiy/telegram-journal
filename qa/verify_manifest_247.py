"""Независимые регрессии генератора: Git blobs, CRLF и повреждения артефактов."""
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools import release_manifest as release


class ManifestRegression(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name)
        self.run_git("init", "-q")
        self.run_git("config", "core.autocrlf", "false")
        (self.repo / ".gitattributes").write_bytes((ROOT / ".gitattributes").read_bytes())
        (self.repo / ".gitignore").write_bytes(b"private/\r\n")
        (self.repo / "model.sha256").write_bytes(b"0" * 64 + b"\r\n")
        (self.repo / "model.gz").write_bytes(b"\x00binary\r\n\xff")
        self.run_git("add", ".")
        self.tree = self.run_git("write-tree").decode().strip()

    def run_git(self, *args):
        return release.git(self.repo, *args)

    def test_windows_crlf_hashes_git_lf_without_mutating_checkout(self):
        before = (self.repo / ".gitignore").read_bytes()
        _, files = release.tree_files(self.repo, self.tree)
        checks = release.parse(release.render(files))
        self.assertEqual(checks[".gitignore"], hashlib.sha256(b"private/\n").hexdigest())
        self.assertEqual(checks["model.sha256"], hashlib.sha256(b"0" * 64 + b"\n").hexdigest())
        self.assertEqual(before, (self.repo / ".gitignore").read_bytes())

    def test_binary_bytes_survive_attributes_and_archive(self):
        _, files = release.tree_files(self.repo, self.tree)
        self.assertEqual(files["model.gz"], b"\x00binary\r\n\xff")
        import io, tarfile
        with tarfile.open(fileobj=io.BytesIO(self.run_git("archive", self.tree))) as archive:
            self.assertEqual(archive.extractfile("model.gz").read(), files["model.gz"])

    def test_rejects_stale_incomplete_and_duplicate_manifests(self):
        _, files = release.tree_files(self.repo, self.tree)
        valid = release.render(files)
        for invalid in (valid.replace(b".gitignore", b"missing.txt"), valid.splitlines(keepends=True)[0], valid + valid):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                (self.repo / "SHA256SUMS").write_bytes(invalid)
                self.run_git("add", "SHA256SUMS")
                release.verify(self.repo, self.run_git("write-tree").decode().strip())

    def test_published_0f9ceee_defect_is_detected(self):
        with self.assertRaisesRegex(ValueError, "SHA256SUMS.*\\.gitignore.*nlp/model-v1"):
            release.verify(ROOT, "0f9ceee3c262314cf3f6b98ef8256ceea951cdde")

    def test_corrupt_model_and_baseline_sidecar_are_rejected(self):
        _, files = release.tree_files(ROOT, "HEAD")
        corrupted = dict(files)
        corrupted["nlp/intent-v1.json.gz"] += b"corrupt"
        with self.assertRaises(ValueError):
            release.verify_models(corrupted)
        corrupted = dict(files)
        corrupted["ops/baseline_2_4_6.sha256"] += b"corrupt"
        with self.assertRaises(ValueError):
            release.verify_baseline(ROOT, corrupted)


if __name__ == "__main__":
    unittest.main(verbosity=2)
