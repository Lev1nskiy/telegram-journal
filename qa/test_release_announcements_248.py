import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from release_announcements import build_announcement_views, generate, load_notes, validate_notes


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

    def test_build_announcement_views_short_teaser_and_full_details(self):
        short_payload, full_payload = build_announcement_views(self.notes, "standard")
        self.assertIsNotNone(full_payload)
        self.assertLess(len(short_payload["text"]), len(full_payload["text"]))
        self.assertIn(self.notes["title"], short_payload["text"])
        from datetime import datetime
        expected_date = datetime.strptime(self.notes["date"], "%Y-%m-%d").strftime("%d.%m.%Y")
        self.assertIn(expected_date, short_payload["text"])
        self.assertIn("Что нового", short_payload["text"])
        self.assertIn("<blockquote>", short_payload["text"])
        first_feature = self.notes["features"][0]
        if ": " in first_feature:
            prefix = first_feature.split(": ", 1)[0]
            self.assertIn(f"<b>{prefix}</b> —", short_payload["text"])
        self.assertIn("Ещё ", short_payload["text"])
        self.assertIn("Подробнее", short_payload["text"])
        self.assertNotIn("успешно установлено", short_payload["text"])
        self.assertNotIn("успешно установлено", full_payload["text"])
        self.assertIn("<blockquote>", full_payload["text"])
        self.assertIn("<blockquote expandable>", full_payload["text"])
        self.assertIn("Что нужно сделать", full_payload["text"])

        verified_short, verified_full = build_announcement_views(
            self.notes, "standard", verified=True, release_commit="b" * 40
        )
        self.assertIn("успешно установлено", verified_short["text"])
        self.assertIn("успешно установлено", verified_full["text"])


if __name__ == "__main__":
    unittest.main()
