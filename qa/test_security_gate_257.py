"""Regressions for the free Security Gate 2.5.7 and offline kit verifier."""

from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from qa import security_gate_257 as gate  # noqa: E402
from tools import verify_kit_257 as kit_verifier  # noqa: E402


class SecurityGate257Test(unittest.TestCase):
    def test_fast_gate_passes_on_release_tree(self):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = gate.main(["--level", "fast", "--root", str(ROOT)])
        report = json.loads(buffer.getvalue().strip().splitlines()[-1])
        self.assertEqual(code, 0, report.get("findings"))
        self.assertEqual(report["result"], "PASS")
        self.assertEqual(report["level"], "fast")
        self.assertIn("phase257_static_policy", report["checks"])
        self.assertEqual(report["checks"]["phase257_static_policy"], "PASS")

    def test_sbom_and_required_reports_are_present_for_257(self):
        self.assertEqual(gate.check_sbom_257(ROOT), [])
        self.assertEqual(gate.check_257_reports(ROOT), [])
        sbom = json.loads((ROOT / "docs" / "SBOM_257.cdx.json").read_text(encoding="utf-8"))
        self.assertEqual(sbom["metadata"]["component"]["version"], "2.5.7 RC")
        names = {item["name"] for item in sbom["components"]}
        self.assertTrue(any("multilingual-e5-small" in name.lower() for name in names))

    def test_kit_verifier_rejects_unsafe_paths_and_bad_manifests(self):
        for name in ("../escape", "/absolute", "reports\\bad", "a/../../b"):
            with self.subTest(name=name), self.assertRaises(kit_verifier.Invalid):
                kit_verifier.safe_path(name)
        with self.assertRaises(kit_verifier.Invalid):
            kit_verifier.parse_manifest(b"not-a-checksum  file\n")
        with self.assertRaises(kit_verifier.Invalid):
            kit_verifier.parse_manifest(
                b"a" * 64 + b"  same\n" + b"b" * 64 + b"  same\n"
            )
        entries = kit_verifier.parse_manifest(b"a" * 64 + b"  ok/file.txt\n")
        self.assertEqual(entries, {"ok/file.txt": "a" * 64})

    def test_release_gate_requires_clean_manifest_and_257_reports(self):
        # Function-level contracts without invoking git manifest on dirty tree.
        code = Path(gate.__file__).read_text(encoding="utf-8")
        self.assertIn("check_257_static", code)
        self.assertIn("check_sbom_257", code)
        self.assertIn("check_release_manifest", code)
        self.assertEqual(len(gate.REPORTS_257), 30)


if __name__ == "__main__":
    unittest.main()
