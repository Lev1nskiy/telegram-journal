"""Private application snapshot; no Telegram requests and no service restart.

Run as root only with a root-owned interpreter and root-owned dependencies. The age private key
is not required on the server. The recipient is supplied explicitly.
"""
import argparse
import hashlib
import io
import importlib.metadata
import json
import os
import pwd
import re
import shutil
import shlex
import sqlite3
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path


class BackupError(Exception):
    pass


def deployment_configuration(key=Path('/etc/telegram-journal/deployment.key'),
                             directory=Path('/var/lib/telegram-journal-deployments')):
    """Ключ издателя и подписанные подтверждения сохраняются только внутри age."""
    candidates=[]
    if key.exists() or key.is_symlink():candidates.append(key)
    if directory.exists() or directory.is_symlink():
        if directory.is_symlink() or not directory.is_dir():raise BackupError('Unsafe deployment directory')
        entries=list(__import__('itertools').islice(directory.glob('event-*.json'),10001))
        if len(entries)>10000:raise BackupError('Deployment history budget exceeded')
        candidates.extend(p for p in (directory/'deployment.pub',directory/'installed.json') if p.exists() or p.is_symlink())
        candidates.extend(entries)
    for path in candidates:
        for component in [*reversed(path.parents),path]:
            info=component.lstat()
            if info.st_uid!=0 or info.st_mode&0o022 or stat.S_ISLNK(info.st_mode):raise BackupError('Untrusted deployment configuration')
        if not path.is_file() or path==key and path.stat().st_mode&0o077:raise BackupError('Unsafe deployment key or configuration')
    return candidates


def snapshot(source, target, timeout=30):
    deadline = time.monotonic() + timeout

    def progress(_status, _remaining, _total):
        if time.monotonic() > deadline:
            raise BackupError("SQLite snapshot timed out")

    with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)) as src:
        with closing(sqlite3.connect(target)) as dst:
            src.backup(dst, pages=256, progress=progress, sleep=0.05)
            if dst.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise BackupError("SQLite integrity check failed")


def verify_key(database, key_path):
    from cryptography.fernet import Fernet
    cipher = Fernet(key_path.read_bytes())
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        checked = 0
        for table, column in (("state", "v"), ("queue", "job"), ("jr_inbox", "data"), ("jn_dialogs", "data"), ("jc_contacts", "data"), ("ja_messages", "observation"),
                              ("ja_versions", "data"), ("ja_versions", "media"), ("jm_tasks", "data"), ("jv_jobs", "data")):
            if table not in tables:
                continue
            for (blob,) in db.execute(f'SELECT "{column}" FROM "{table}" WHERE "{column}" IS NOT NULL'):
                cipher.decrypt(blob)
                checked += 1
        if checked == 0:
            raise BackupError("Database has no encrypted records to validate against its key")
    return checked


def add_bytes(archive, name, data):
    info = tarfile.TarInfo(name)
    info.size, info.mode = len(data), 0o600
    archive.addfile(info, io.BytesIO(data))


def encrypt_bundle(app, pairs, extra_paths, destination, recipient, metadata):
    age = shutil.which("age")
    if not age:
        raise BackupError("age is not installed")
    process = subprocess.Popen([age, "-r", recipient, "-o", str(destination)], stdin=subprocess.PIPE,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    databases = {source: copy for source, copy, _key in pairs}
    try:
        with tarfile.open(fileobj=process.stdin, mode="w|gz") as archive:
            for path in sorted(app.rglob("*")):
                relative = path.relative_to(app)
                if any(part in (".git", ".venv", "venv", "__pycache__") for part in relative.parts):
                    continue
                if path.is_symlink():
                    raise BackupError("Application contains a symlink; review its backup scope first")
                if path.is_dir():
                    continue
                if not stat.S_ISREG(path.stat().st_mode):
                    raise BackupError("Application contains a non-regular file")
                database_file = path.name.partition(".sqlite3")[0] + ".sqlite3"
                if path.with_name(database_file) in databases and path != path.with_name(database_file):
                    continue
                if path.suffix == ".sqlite3" and path not in databases:
                    raise BackupError("New database discovered during backup; rerun the snapshot")
                source = databases.get(path, path)
                archive.add(source, arcname="app/" + relative.as_posix(), recursive=False)
            for source, _copy, key in pairs:
                if key is not None:
                    archive.add(key, arcname="keys/" + key.name, recursive=False)
            for path in extra_paths:
                archive.add(path, arcname="system/" + path.as_posix().lstrip("/"), recursive=False)
            add_bytes(archive, "backup-metadata.json", json.dumps(metadata, indent=2).encode())
        process.stdin.close()
        if process.wait(timeout=30) != 0:
            raise BackupError("age encryption failed")
    except BaseException:
        if process.stdin and not process.stdin.closed:
            process.stdin.close()
        if process.poll() is None:
            process.kill()
        process.wait()
        destination.unlink(missing_ok=True)
        raise


def service_context(unit, app):
    if not re.fullmatch(r"[a-zA-Z0-9_.@-]+", unit):
        raise BackupError("Unexpected service name")
    result = subprocess.run(["systemctl", "show", unit, "-p", "MainPID", "-p", "WorkingDirectory",
                             "-p", "FragmentPath", "-p", "EnvironmentFiles", "-p", "DropInPaths", "-p", "Environment", "-p", "User"],
                            check=True, capture_output=True, text=True)
    info = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
    if Path(info.get("WorkingDirectory", "")).resolve() != app or not info.get("MainPID", "0").isdigit():
        raise BackupError("Service does not match the application directory")
    process = Path("/proc") / info["MainPID"] / "environ"
    environment = {}
    for entry in (process.read_bytes().split(b"\0") if info["MainPID"] != "0" else []):
        name, separator, value = entry.partition(b"=")
        if separator and name in (b"HOME", b"BOT_TOKEN"):
            environment[name.decode()] = value.decode()
    paths = [Path(info["FragmentPath"])] if info.get("FragmentPath") else []
    paths.extend(Path(value) for value in info.get("DropInPaths", "").split())
    remaining = info.get("EnvironmentFiles", "")
    matches = list(re.finditer(r"(\S+) \(ignore_errors=(yes|no)\)", remaining))
    if re.sub(r"\S+ \(ignore_errors=(?:yes|no)\)", "", remaining).strip():
        raise BackupError("Review service environment file paths before backup")
    for match in matches:
        path = Path(match[1])
        if path.exists() or match[2] == "no":
            paths.append(path)
    if info["MainPID"] == "0":
        # Остановленная служба: не угадываем HOME и не исполняем EnvironmentFile.
        # Поддерживаем обычные присваивания systemd; сложный синтаксис отклоняется.
        if info.get("User") != "journal":raise BackupError("Unexpected offline service identity")
        for entry in shlex.split(info.get("Environment", "")):
            name,separator,value=entry.partition("=")
            if separator and name in ("HOME","BOT_TOKEN"):environment[name]=value
        for path in paths:
            for component in [*reversed(path.parents),path]:
                value=component.lstat()
                if value.st_uid!=0 or value.st_mode&0o022 or stat.S_ISLNK(value.st_mode):raise BackupError("Untrusted offline service configuration")
        for match in matches:
            path=Path(match[1])
            if not path.exists() and match[2]=="yes":continue
            if path.stat().st_size>1024*1024:raise BackupError("Environment file exceeds budget")
            for line in path.read_text(encoding="utf-8").splitlines():
                name,separator,value=line.strip().partition("=")
                if separator and name in ("HOME","BOT_TOKEN"):
                    try:parts=shlex.split(value)
                    except ValueError:raise BackupError("Unsupported offline environment syntax") from None
                    if len(parts)!=1 or any(c in value for c in ("\\","%","\x00")):
                        raise BackupError("Unsupported offline environment syntax")
                    environment[name]=parts[0]
        environment.setdefault("HOME",pwd.getpwnam("journal").pw_dir)
        if not Path(environment["HOME"]).is_absolute():raise BackupError("Offline HOME must be absolute")
    return environment, paths


def main(*, deployment_key=Path('/etc/telegram-journal/deployment.key'),
         deployment_dir=Path('/var/lib/telegram-journal-deployments')):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", type=Path, default=Path("/opt/telegram-journal/app"))
    parser.add_argument("--key-dir", type=Path)
    parser.add_argument("--user", default="journal")
    parser.add_argument("--service", help="Capture the unit and selected HOME/BOT_TOKEN privately")
    parser.add_argument("--recipient", required=True, help="age1... public recipient, never a private key")
    parser.add_argument("--output-dir", type=Path, default=Path("/var/backups/telegram-journal"))
    parser.add_argument("--include", type=Path, action="append", default=[], help="Additional explicit configuration file")
    args = parser.parse_args()
    if os.geteuid() != 0:
        raise BackupError("Run as root so the private destination is protected")
    if not re.fullmatch(r"age1[0-9a-z]+", args.recipient):
        raise BackupError("Expected an age public recipient")
    os.umask(0o077)
    app = args.app.resolve(strict=True)
    output = args.output_dir.resolve()
    if output == app or app in output.parents:
        raise BackupError("Backup destination must be outside the application")
    output.mkdir(mode=0o700, parents=True, exist_ok=True)
    if output.stat().st_uid != 0 or output.stat().st_mode & 0o077:
        raise BackupError("Backup directory must be owned by root with mode 0700")
    environment, service_files = service_context(args.service, app) if args.service else ({}, [])
    args.include.extend(service_files)
    args.include.extend(deployment_configuration(deployment_key, deployment_dir))
    args.include=list(dict.fromkeys(args.include))
    key_dir = args.key_dir or Path(environment.get("HOME") or pwd.getpwnam(args.user).pw_dir) / ".telegram-journal-keys"
    if not (app / ".bot-token").is_file() and not environment.get("BOT_TOKEN"):
        raise BackupError("No token file or selected service token is included in the snapshot")
    databases = sorted(app.glob("journal-*.sqlite3"))
    if not databases:
        raise BackupError("No application database found")
    for source in databases:
        if source.is_symlink() or not re.fullmatch(r"journal-[0-9]+\.sqlite3", source.name):
            raise BackupError("Unexpected database path")
    for path in args.include:
        if not path.is_absolute() or not path.is_file() or path.is_symlink():
            raise BackupError("Additional configuration must be an absolute regular file")
    if not shutil.which("age"):
        raise BackupError("age is not installed")
    total = sum(path.stat().st_size for path in app.rglob("*") if path.is_file() and not path.is_symlink())
    if shutil.disk_usage(output).free < total * 2 + 128 * 1024**2:
        raise BackupError("Insufficient free space for a snapshot and encrypted backup")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    partial = output / ("application-" + stamp + ".tar.gz.age.partial")
    destination = output / partial.name.removesuffix(".partial")
    with tempfile.TemporaryDirectory(prefix=".snapshot-", dir=output) as folder:
        pairs = []
        def save_database(source):
            key = key_dir / (source.stem.removeprefix("journal-") + ".key")
            if source.is_symlink() or not key.is_file() or key.is_symlink():
                raise BackupError("The original application encryption key is required")
            copy = Path(folder) / (str(len(pairs)) + ".sqlite3")
            snapshot(source, copy)
            verify_key(copy, key)
            pairs.append((source, copy, key))

        # Snapshot the account registry and polling cursor before the tenant data.
        for source in databases:
            save_database(source)
        for source in databases:
            bot_id = source.stem.removeprefix("journal-")
            accounts = app / f"accounts-{bot_id}"
            if accounts.is_symlink():
                raise BackupError("Unexpected account directory")
            for profile in sorted(accounts.glob("journal-*.sqlite3")):
                if not re.fullmatch(rf"journal-{bot_id}-[0-9]+\.sqlite3", profile.name):
                    raise BackupError("Unexpected account database path")
                save_database(profile)
        # Global voice quota contains counters/HMAC slots only, has no profile key.
        control = app / "voice-control.sqlite3"
        if control.exists():
            if control.is_symlink(): raise BackupError("Unsafe voice quota database")
            copy = Path(folder) / "voice-control.sqlite3"
            snapshot(control, copy)
            with closing(sqlite3.connect(copy)) as db:
                if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise BackupError("Voice quota integrity failure")
            pairs.append((control, copy, None))
        freeze = "\n".join(sorted(f"{dist.metadata['Name']}=={dist.version}"
                                  for dist in importlib.metadata.distributions() if dist.metadata['Name']))
        metadata = {"format": 1, "created_at_utc": stamp, "python": sys.version,
                    "database_count": len(pairs), "dependencies": freeze,
                    "service_environment": environment,
                    "exclusions": [".git", ".venv", "venv", "__pycache__"],
                    "scope": "application snapshots, keys, application configuration and explicit system files"}
        encrypt_bundle(app, pairs, args.include, partial, args.recipient, metadata)
    os.replace(partial, destination)
    digest = hashlib.sha256()
    with destination.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    checksum = destination.with_suffix(destination.suffix + ".sha256")
    checksum.write_text(digest.hexdigest() + "  " + destination.name + "\n")
    print("Application backup created; SQLite integrity and key checks passed.")
    print(destination)
    print("Recipient-side age decryption and full restore have not been checked.")


if __name__ == "__main__":
    try:
        main()
    except (BackupError, OSError, ValueError, sqlite3.Error, subprocess.SubprocessError, ImportError):
        print("Backup failed; original application and configuration were not modified.", file=sys.stderr)
        sys.exit(1)
    except Exception:
        # Never expose exception payloads that could contain private data.
        print("Backup verification failed; no verified backup is available.", file=sys.stderr)
        sys.exit(1)
