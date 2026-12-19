"""Root-only подтверждение уже проверенного развёртывания, без отправок Telegram.

Выполнять из защищённого stage под защищённым runtime после установщика.
Приватный ключ не передаётся runtime службы и не сохраняется в репозитории.
"""
import argparse
import ast
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import time
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PrivateFormat, NoEncryption, PublicFormat
from deployment_events import canonical, protected_read
from ops.check_health import check
from ops.release_files import manifest
from release_announcements import load_notes, version_key

SUPPORTED_VERSIONS = (
    "2.5.2 RC", "2.5.3 RC", "2.5.4 RC", "2.5.5 RC", "2.5.5.1 RC",
    "2.5.5.2 RC", "2.5.6 RC", "2.5.6.1 RC", "2.5.6.2 RC", "2.5.7 RC", "2.5.7.1 RC",
    "2.5.7.3-journal", "2.5.8 RC", "2.5.8.1 RC",
)


def release_runtime(version):
    return f"/opt/journal-runtime-{version.removesuffix(' RC').removesuffix('-journal')}/bin/python"


def process_arguments(pid):
    return Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")


def root_path(path, directory=False):
    path = Path(path)
    for entry in [*reversed(path.parents), path]:
        info = entry.lstat()
        if info.st_uid != 0 or info.st_mode & 0o022 or stat.S_ISLNK(info.st_mode):
            raise ValueError("Недоверенный Deployment-путь")
    if directory and not path.is_dir():
        raise ValueError("Нужен каталог Deployment")


def write_atomic(path, data, mode=0o644):
    root_path(path.parent, directory=True)
    fd, name = tempfile.mkstemp(prefix=".pending-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            os.fchmod(stream.fileno(), mode)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        Path(name).unlink(missing_ok=True)


def systemd(unit, prop):
    return subprocess.check_output(["systemctl", "show", unit, "-p", prop, "--value"], text=True).strip()


def verify_encrypted_backup(backup):
    """Validate the protected age file and its exact-name checksum."""
    if not backup.is_absolute():
        raise ValueError("Нужен абсолютный путь резервной копии")
    root_path(backup)
    info = backup.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077 or not backup.name.endswith(".tar.gz.age"):
        raise ValueError("Недоверенный зашифрованный backup")
    header = b"age-encryption.org/v1\n"
    checksum = hashlib.sha256()
    with backup.open("rb") as stream:
        if stream.read(len(header)) != header:
            raise ValueError("Backup не является age-файлом")
        checksum.update(header)
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            checksum.update(block)
    expected = protected_read(backup.with_suffix(backup.suffix + ".sha256"), 1024).decode().split()
    if expected != [checksum.hexdigest(), backup.name]:
        raise ValueError("Контрольная сумма backup не подтверждена")


def create_receipt(app, backup, commit, previous, environment="production", enabled=False,
                   directory=Path("/var/lib/telegram-journal-deployments"),
                   key_path=Path("/etc/telegram-journal/deployment.key")):
    if os.geteuid() != 0 or not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("Нужны root и точный SHA проверенного релиза")
    if environment not in ("production", "staging", "test"):
        raise ValueError("Неизвестное окружение")
    version_key(previous)
    # Источник истины — защищённый stage, из которого вызван root-помощник.
    stage = Path(__file__).resolve().parents[1]
    root_path(stage, directory=True)
    from search_model import default_encoder
    default_encoder().encode(['Проверка модели релиза.'],query=True)
    stage_entries = manifest(stage)
    entries = manifest(app)
    if entries != stage_entries:
        raise ValueError("Установленное дерево не совпадает с защищённым релизным stage")
    source = ast.parse((app / "bot_22_experimental.py").read_text(encoding="utf-8"))
    versions = [node.value.value for node in source.body if isinstance(node, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == "VERSION" for t in node.targets)
                and isinstance(node.value, ast.Constant)]
    if len(versions) != 1 or versions[0] not in SUPPORTED_VERSIONS:
        raise ValueError("Установленная версия не поддерживается этим установщиком")
    if check(app / ".journal-health.json") != 0:
        raise ValueError("Health не подтверждён")
    unit = "telegram-journal.service"
    version = versions[0]
    expected_runtime = release_runtime(version)
    if (systemd(unit, "ActiveState") != "active" or systemd(unit, "User") != "journal"
            or systemd(unit, "WorkingDirectory") != str(app)
            or "path=" + expected_runtime + " ;" not in systemd(unit, "ExecStart")
            or systemd(unit, "Description") != f"Telegram Journal {version}"):
        raise ValueError("Systemd выбрал другую службу/версию/runtime")
    pid = int(systemd(unit, "MainPID"))
    args = process_arguments(pid)
    if args[:2] != [expected_runtime.encode(), str(app / "bot_22_experimental.py").encode()]:
        raise ValueError("Процесс не соответствует установленной версии")
    verify_encrypted_backup(backup)
    notes = load_notes(app / "release_notes.json", version=versions[0], expected_digest=entries["release_notes.json"])
    created = not directory.exists()
    directory.mkdir(mode=0o755, parents=True, exist_ok=True)
    if created:
        # Установщик использует umask 077; receipt должен читаться службой journal.
        directory.chmod(0o755)
    root_path(directory, directory=True)
    if sum(1 for _ in directory.glob("event-*.json")) >= 10000:
        raise ValueError("Достигнут бюджет истории Deployment Event")
    key_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    root_path(key_path.parent, directory=True)
    if not key_path.exists():
        key = Ed25519PrivateKey.generate()
        fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "wb") as output:
            output.write(key.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption()))
            output.flush()
            os.fsync(output.fileno())
    key_info = key_path.lstat()
    if key_info.st_mode & 0o077 or not stat.S_ISREG(key_info.st_mode):
        raise ValueError("Приватный Deployment-ключ должен быть root:root 0600")
    key = Ed25519PrivateKey.from_private_bytes(protected_read(key_path, 32))
    public = key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    public_path = directory / "deployment.pub"
    if public_path.exists() and protected_read(public_path, 32) != public:
        raise ValueError("Публичный Deployment-ключ не соответствует сохранённому приватному")
    if not public_path.exists():
        write_atomic(public_path, public)
    identity = {"release_version": versions[0], "release_commit": commit, "environment": environment,
                "manifest_sha256": entries["SHA256SUMS"], "release_notes_sha256": entries["release_notes.json"],
                "release_notes_canonical_sha256": hashlib.sha256(canonical(notes)).hexdigest()}
    event = {"type": "DEPLOYMENT_VERIFIED", "deployment_id": str(uuid.uuid4()),
             "release_version": versions[0], "release_commit": commit, "previous_version": previous,
             "environment": environment, "deployed_at": time.time(), "manifest_verified": True,
             "health_verified": True, "backup_verified": True, "manifest_sha256": entries["SHA256SUMS"],
             "release_notes_reference": {"name": "release_notes.json", "sha256": entries["release_notes.json"]},
             "release_notes": notes, "announcement_enabled": bool(enabled)}
    envelope = {"event": event, "signature": base64.b64encode(key.sign(canonical(event))).decode()}
    write_atomic(directory / "installed.json", canonical(identity) + b"\n")
    target = directory / ("event-" + time.strftime("%Y%m%dT%H%M%S", time.gmtime()) + "-" + event["deployment_id"] + ".json")
    write_atomic(target, canonical(envelope) + b"\n")
    return event["deployment_id"]


if __name__ == "__main__":
    if sys.argv[1:2] == ["--verify-backup"]:
        backup_parser = argparse.ArgumentParser()
        backup_parser.add_argument("--verify-backup", type=Path, required=True)
        args = backup_parser.parse_args()
        try:
            verify_encrypted_backup(args.verify_backup)
        except (OSError, ValueError):
            raise SystemExit("Не подтверждены формат, защита или контрольная сумма резервной копии.") from None
        raise SystemExit(0)

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", type=Path, required=True)
    parser.add_argument("--backup", type=Path, required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--previous-version", default="2.4.8 RC")
    parser.add_argument("--environment", default="production", choices=("production", "staging", "test"))
    parser.add_argument("--no-announcement", action="store_true")
    args = parser.parse_args()
    ident = create_receipt(args.app, args.backup, args.commit, args.previous_version,
                           args.environment, not args.no_announcement)
    print("DEPLOYMENT_VERIFIED: " + ident)
