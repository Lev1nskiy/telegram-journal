import copy
import unittest

from deployment_events import VerifiedDeployment, verify_envelope
from qa.deployment_fixture_248 import SignedFixture


class DeploymentEventTest(unittest.TestCase):
    def setUp(self):
        self.fixture = SignedFixture()

    def test_real_ed25519_signature_is_verified(self):
        verified = self.fixture.verify()
        self.assertEqual(verified.data["release_commit"], "a" * 40)

    def test_unsigned_event_cannot_be_wrapped_as_verified(self):
        with self.assertRaises(ValueError):
            VerifiedDeployment(b"{}")

    def test_missing_health_is_rejected_even_when_signed(self):
        self.fixture.event["health_verified"] = False
        with self.assertRaises(ValueError):
            self.fixture.verify()

    def test_failed_manifest_is_rejected_even_when_signed(self):
        self.fixture.event["manifest_verified"] = False
        with self.assertRaises(ValueError):
            self.fixture.verify()

    def test_unverified_backup_is_rejected(self):
        self.fixture.event["backup_verified"] = False
        with self.assertRaises(ValueError):
            self.fixture.verify()

    def test_wrong_commit_is_rejected(self):
        self.fixture.event["release_commit"] = "c" * 40
        with self.assertRaises(ValueError):
            self.fixture.verify()

    def test_wrong_version_is_rejected(self):
        self.fixture.event["release_version"] = "2.4.9 RC"
        with self.assertRaises(ValueError):
            self.fixture.verify()

    def test_other_environment_is_rejected(self):
        self.fixture.event["environment"] = "production"
        with self.assertRaises(ValueError):
            self.fixture.verify()

    def test_tampering_after_signature_is_rejected(self):
        envelope = self.fixture.envelope()
        envelope["event"] = copy.deepcopy(envelope["event"])
        envelope["event"]["release_commit"] = "c" * 40
        with self.assertRaises(ValueError):
            verify_envelope(envelope, self.fixture.public, self.fixture.identity, self.fixture.notes['version'], "test")

    def test_changed_notes_are_rejected_even_with_valid_event_signature(self):
        self.fixture.event["release_notes"] = copy.deepcopy(self.fixture.notes)
        self.fixture.event["release_notes"]["features"] = ["Другое содержимое"]
        with self.assertRaises(ValueError):
            self.fixture.verify()

    def test_changed_note_reference_is_rejected(self):
        self.fixture.event["release_notes_reference"]["sha256"] = "0" * 64
        with self.assertRaises(ValueError):
            self.fixture.verify()

    def test_restart_and_redeploy_have_same_release_key(self):
        first = self.fixture.verify()
        self.fixture.event["deployment_id"] = "another-deployment"
        self.assertEqual(first.release_key, self.fixture.verify().release_key)

    def test_boolean_check_cannot_be_string_true(self):
        self.fixture.event["health_verified"] = "true"
        with self.assertRaises(ValueError):
            self.fixture.verify()

    def test_manifest_digest_must_match_installed_identity(self):
        self.fixture.event["manifest_sha256"] = "0" * 64
        with self.assertRaises(ValueError):
            self.fixture.verify()

    def test_signature_from_another_key_is_rejected(self):
        other = SignedFixture()
        with self.assertRaises(ValueError):
            verify_envelope(self.fixture.envelope(), other.public, self.fixture.identity, self.fixture.notes['version'], "test")


if __name__ == "__main__":
    unittest.main()
