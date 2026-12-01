"""Ключи и данные только для синтетических проверок; production ключей здесь нет."""
import base64
import hashlib
import time
import uuid
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from deployment_events import canonical, verify_envelope
from release_announcements import load_notes


class SignedFixture:
    def __init__(self):
        self.key = Ed25519PrivateKey.generate()
        self.public = self.key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        self.notes = load_notes()
        raw = Path(__file__).resolve().parents[1].joinpath("release_notes.json").read_bytes()
        self.identity = {"release_version": self.notes["version"], "release_commit": "a" * 40,
            "environment": "test", "manifest_sha256": "b" * 64,
            "release_notes_sha256": hashlib.sha256(raw).hexdigest(),
            "release_notes_canonical_sha256": hashlib.sha256(canonical(self.notes)).hexdigest()}
        self.event = {"type": "DEPLOYMENT_VERIFIED", "deployment_id": str(uuid.uuid4()),
            "release_version": self.notes["version"], "release_commit": "a" * 40,
            "previous_version": "2.4.7 RC", "environment": "test", "deployed_at": time.time(),
            "manifest_verified": True, "health_verified": True, "backup_verified": True,
            "manifest_sha256": "b" * 64, "release_notes_reference": {"name": "release_notes.json", "sha256": hashlib.sha256(raw).hexdigest()},
            "release_notes": self.notes, "announcement_enabled": True}

    def envelope(self):
        return {"event": self.event, "signature": base64.b64encode(self.key.sign(canonical(self.event))).decode()}

    def verify(self):
        return verify_envelope(self.envelope(), self.public, self.identity, self.notes["version"], "test")
