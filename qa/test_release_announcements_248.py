import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from release_announcements import generate, load_notes, validate_notes


class AnnouncementTest(unittest.TestCase):
    def setUp(self):
        self.notes = load_notes()

    def test_all_modes_are_deterministic_and_bounded(self):
        payloads = [generate(self.notes, mode) for mode in ("compact", "standard", "detailed")]
        self.assertLess(len(payloads[0]["text"]), len(payloads[1]["text"]))
        self.assertTrue(all(len(p["text"].encode("utf-16-le")) // 2 <= 4096 for p in payloads))
        self.assertEqual(generate(self.notes), generate(self.notes))

    def test_manual_preview_never_claims_successful_deployment(self):
        self.assertNotIn("успешно установлено", generate(self.notes)["text"])

    def test_verified_announcement_binds_commit(self):
        self.assertIn("успешно установлено", generate(self.notes, verified=True, release_commit="a" * 40)["text"])
        with self.assertRaises(ValueError):
            generate(self.notes, verified=True)

    def test_text_is_escaped_and_no_infrastructure_fields_allowed(self):
        notes = copy.deepcopy(self.notes)
        notes["features"] = ["<script> & <b>текст</b>"]
        text = generate(notes)["text"]
        self.assertIn("&lt;script&gt;", text)
        self.assertNotIn("<script>", text)
        notes["secret"] = "fixture"
        with self.assertRaises(ValueError):
            validate_notes(notes)

    def test_version_and_digest_mismatch_are_rejected(self):
        with self.assertRaises(ValueError):
            load_notes(version="9.9.9")
        with self.assertRaises(ValueError):
            load_notes(expected_digest="0" * 64)

    def test_pinned_raw_bytes_are_checked_before_generation(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "notes.json"
            raw = json.dumps(self.notes).encode()
            path.write_bytes(raw)
            digest = hashlib.sha256(raw).hexdigest()
            self.assertEqual(load_notes(path, expected_digest=digest), self.notes)
            path.write_bytes(raw + b" ")
            with self.assertRaises(ValueError):
                load_notes(path, expected_digest=digest)


if __name__ == "__main__":
    unittest.main()
