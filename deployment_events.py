"""Подписанные события доверенной установки; пользовательский ввод не источник.

Приватный Ed25519-ключ хранится вне app и недоступен пользователю службы.
Runtime читает только root-owned публичный ключ, provenance и подписанные JSON.
"""
import base64
from dataclasses import dataclass, field
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import time

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from release_announcements import validate_notes, version_key

EVENT_FIELDS = {"type", "deployment_id", "release_version", "release_commit", "previous_version", "environment",
                "deployed_at", "manifest_verified", "health_verified", "backup_verified", "manifest_sha256",
                "release_notes_reference", "release_notes", "announcement_enabled"}
_VERIFIED_SEAL = object()


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


@dataclass(frozen=True)
class VerifiedDeployment:
    raw: bytes
    _seal: object = field(default=None, repr=False, compare=False)

    def __post_init__(self):
        if self._seal is not _VERIFIED_SEAL:
            raise ValueError("Deployment Event должен пройти проверку подписи")

    @property
    def data(self):
        return json.loads(self.raw)

    @property
    def release_key(self):
        data = self.data
        return hashlib.sha256(canonical([data["environment"], version_key(data["release_version"])] )).hexdigest()


def verify_envelope(envelope, public_key, identity, expected_version, environment="production"):
    if not isinstance(envelope, dict) or set(envelope) != {"event", "signature"}:
        raise ValueError("Некорректное Deployment Event")
    event = envelope["event"]
    if not isinstance(event, dict) or set(event) != EVENT_FIELDS:
        raise ValueError("Неверные поля Deployment Event")
    raw = canonical(event)
    if len(raw) > 32768:
        raise ValueError("Слишком большое Deployment Event")
    try:
        signature = base64.b64decode(envelope["signature"], validate=True)
        Ed25519PublicKey.from_public_bytes(public_key).verify(signature, raw)
    except Exception:
        raise ValueError("Подпись Deployment Event не подтверждена") from None
    if event["type"] != "DEPLOYMENT_VERIFIED" or event["environment"] != environment:
        raise ValueError("Неверный тип/окружение Deployment Event")
    if not isinstance(event["deployment_id"], str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", event["deployment_id"]):
        raise ValueError("Неверный deployment_id")
    for key in ("manifest_verified", "health_verified", "backup_verified"):
        if event[key] is not True:
            raise ValueError("Обязательная проверка установки не пройдена: " + key)
    if type(event["announcement_enabled"]) is not bool:
        raise ValueError("Неверная политика объявления")
    if type(event["deployed_at"]) not in (int, float) or not 0 < event["deployed_at"] <= time.time() + 300:
        raise ValueError("Неверное время установки")
    version_key(event["previous_version"])
    if version_key(event["release_version"]) != version_key(expected_version):
        raise ValueError("Событие относится к другой запущенной версии")
    if not isinstance(event["release_commit"], str) or not re.fullmatch(r"[0-9a-f]{40}", event["release_commit"]):
        raise ValueError("Неверный SHA релиза")
    for field in ("release_version", "release_commit", "manifest_sha256", "environment"):
        if event[field] != identity.get(field):
            raise ValueError("Событие не совпадает с установленным provenance: " + field)
    notes = validate_notes(event["release_notes"])
    if notes["version"] != event["release_version"]:
        raise ValueError("Версии Release Notes и установки не совпадают")
    if hashlib.sha256(canonical(notes)).hexdigest() != identity.get("release_notes_canonical_sha256"):
        raise ValueError("Содержимое Release Notes не совпадает с установленным provenance")
    reference = event["release_notes_reference"]
    if (not isinstance(reference, dict) or set(reference) != {"name", "sha256"}
            or reference["name"] != "release_notes.json"
            or not re.fullmatch(r"[0-9a-f]{64}", reference.get("sha256", ""))
            or reference["sha256"] != identity.get("release_notes_sha256")):
        raise ValueError("Release Notes не совпадают с установленным provenance")
    return VerifiedDeployment(raw, _VERIFIED_SEAL)


def protected_read(path, maximum=65536):
    """Никаких пользовательских ключей/receipt и симлинков в цепочке пути."""
    path = Path(path)
    if not path.is_absolute():
        raise ValueError("Нужен абсолютный доверенный путь")
    for component in [*reversed(path.parents), path]:
        info = component.lstat()
        if info.st_uid != 0 or info.st_mode & 0o022 or stat.S_ISLNK(info.st_mode):
            raise ValueError("Deployment-путь доступен для записи не-root пользователю")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022 or info.st_size > maximum:
            raise ValueError("Недопустимый Deployment-файл")
        return stream.read(maximum + 1)


class DeploymentInbox:
    def __init__(self, manager):
        self.manager = manager
        self.directory = Path(os.environ.get("JOURNAL_DEPLOYMENT_EVENTS_DIR", "/var/lib/telegram-journal-deployments"))
        self.public_key = Path(os.environ.get("JOURNAL_DEPLOYMENT_PUBLIC_KEY", str(self.directory / "deployment.pub")))
        self.environment = os.environ.get("JOURNAL_DEPLOYMENT_ENVIRONMENT", "production")
        self.seen = {}
        self.status='NOT_CONFIGURED'
        self.retry_at=0.;self.last_error=None

    async def step(self):
        if time.monotonic()<self.retry_at:return
        if not self.directory.exists() or not self.public_key.exists():
            return
        # Нельзя начинать чтение большого дерева под контролем пользователя.
        key = protected_read(self.public_key, 32)
        if len(key) != 32:
            raise ValueError("Неверный публичный Deployment-ключ")
        identity = json.loads(protected_read(self.directory / "installed.json"))
        runtime = self.manager.runtime
        if version_key(identity.get('release_version','0.0.0')) != version_key(runtime.bot.VERSION):
            self.status='WAITING_FOR_CURRENT_RECEIPT';return
        app = runtime.path.parent
        installed_manifest = app / "SHA256SUMS"
        installed_notes = app / "release_notes.json"
        if (hashlib.sha256(installed_manifest.read_bytes()).hexdigest() != identity.get("manifest_sha256")
                or hashlib.sha256(installed_notes.read_bytes()).hexdigest() != identity.get("release_notes_sha256")):
            raise ValueError("Установленные файлы не совпадают с Deployment provenance")
        self.status='READY';self.last_error=None
        # Перебор ограничен; подтверждённые/отклонённые события отмечаются в БД,
        # временная ошибка БД не отмечает файл обработанным.
        import itertools
        names = sorted((p.name for p in itertools.islice(self.directory.glob("event-*.json"), 10001)), reverse=True)
        if len(names) > 10000:
            raise ValueError("Превышен бюджет истории Deployment Event")
        pending = []
        for name in names:
            info = (self.directory / name).lstat()
            stamp = (info.st_ino, info.st_mtime_ns, info.st_size)
            if self.seen.get(name) != stamp:
                pending.append((name, stamp))
            if len(pending) == 16:
                break
        for name, stamp in pending:
            raw = protected_read(self.directory / name)
            fingerprint = hashlib.sha256(raw).hexdigest()
            if self.manager.db.execute("SELECT 1 FROM jb_event_files WHERE fingerprint=?", (fingerprint,)).fetchone():
                self.seen[name] = stamp
                continue
            try:
                envelope = json.loads(raw)
                verified = verify_envelope(envelope, key, identity, runtime.bot.VERSION, self.environment)
                from ops.release_files import manifest
                manifest(app)
            except ValueError:
                with self.manager.db:
                    self.manager.db.execute("INSERT OR IGNORE INTO jb_event_files VALUES (?,?)", (fingerprint, "REJECTED"))
                self.seen[name] = stamp
                continue
            await self.manager.ingest_deployment(verified)
            with self.manager.db:
                self.manager.db.execute("INSERT OR IGNORE INTO jb_event_files VALUES (?,?)", (fingerprint, "PROCESSED"))
            self.seen[name] = stamp
