"""Regressions for Security Gate 2.5.7.1 and the offline 2571 kit verifier."""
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

from qa import security_gate_2571 as gate  # noqa: E402
from tools import verify_kit_2571 as kit_verifier  # noqa: E402


class SecurityGate2571Test(unittest.TestCase):
    def test_fast_gate_passes_on_release_tree(self):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = gate.main(["--level", "fast", "--root", str(ROOT)])
        report = json.loads(buffer.getvalue().strip().splitlines()[-1])
        self.assertEqual(code, 0, report.get("findings"))
        self.assertEqual(report["result"], "PASS")
        self.assertEqual(report["level"], "fast")
        self.assertIn("phase2571_static_policy", report["checks"])
        self.assertEqual(report["checks"]["phase2571_static_policy"], "PASS")

    def test_sbom_and_required_reports_are_present_for_2571(self):
        self.assertEqual(gate.check_sbom_2571(ROOT), [])
        self.assertEqual(gate.check_2571_reports(ROOT), [])
        sbom = json.loads((ROOT / "docs" / "SBOM_2571.cdx.json").read_text(encoding="utf-8"))
        self.assertEqual(sbom["metadata"]["component"]["version"], "2.5.7.1 RC")
        names = {item["name"] for item in sbom["components"]}
        self.assertTrue(any("multilingual-e5-small" in name.lower() for name in names))

    def test_kit_verifier_rejects_unsafe_paths_and_bad_manifests(self):
        for name in ("../escape", "/absolute", "reports\\bad", "a/../../b"):
            with self.subTest(name=name), self.assertRaises(kit_verifier.Invalid):
                kit_verifier.safe_path(name)
        with self.assertRaises(kit_verifier.Invalid):
            kit_verifier.parse_manifest(b"not-a-checksum  file\n")
        with self.assertRaises(kit_verifier.Invalid):
            kit_verifier.parse_manifest(b"a" * 64 + b"  same\n" + b"b" * 64 + b"  same\n")
        entries = kit_verifier.parse_manifest(b"a" * 64 + b"  ok/file.txt\n")
        self.assertEqual(entries, {"ok/file.txt": "a" * 64})

    def test_release_gate_contract_has_36_reports_and_2571_checks(self):
        code = Path(gate.__file__).read_text(encoding="utf-8")
        self.assertIn("check_2571_static", code)
        self.assertIn("check_sbom_2571", code)
        self.assertIn("check_release_manifest", code)
        self.assertEqual(len(gate.REPORTS_2571), 36)
        self.assertEqual(len(set(gate.REPORTS_2571)), 36)

    def test_new_security_inventory_is_not_below_150(self):
        from qa import security_2571_cases
        categories = security_2571_cases.all_cases()
        self.assertGreaterEqual(sum(len(v) for v in categories.values()), 150)
        self.assertGreaterEqual(len(categories), 6)


if __name__ == "__main__":
    unittest.main()
