"""Validated public-code replacement with a code-only rollback descriptor."""
import argparse
import hashlib
import json
import os
import re
import shutil
import tempfile
from pathlib import Path


def safe_path(root, name):
    path = Path(name)
    if (path.is_absolute() or not path.parts or any(p in (".", "..") for p in path.parts)
            or any(p.startswith(".") and p != ".gitignore" for p in path.parts)
            or path.suffix.lower() in (".key", ".pem", ".sqlite", ".sqlite3", ".db", ".age")):
        raise ValueError("Release contains a private or unsafe path")
    result = root / path
    if result.resolve() != root.resolve() / path:
        raise ValueError("Symlinks cannot expand the release scope")
    return result


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def manifest(root):
    files = {}
    for line in (root / "SHA256SUMS").read_text().splitlines():
        if not line.strip():
            continue
        match = re.fullmatch(r"([0-9a-f]{64})  (.+)", line)
        if not match or match[2] in files:
            raise ValueError("Invalid or repeated release manifest entry")
        path = safe_path(root, match[2])
        if not path.is_file() or path.is_symlink() or digest(path) != match[1]:
            raise ValueError("Release file checksum mismatch")
        files[match[2]] = match[1]
    required = {"bot_22_experimental.py", "dialog_archive.py", "reply_media_probe.py", "archive_media.py",
                "archive_search.py", "journal_memory.py", "journal_accounts.py", "journal_diagnostics.py", "event_inspector.py",
                "ops/release_files.py"}
    if not required.issubset(files):
        raise ValueError("Incomplete release manifest")
    files["SHA256SUMS"] = digest(root / "SHA256SUMS")
    return files


def atomic_copy(source, target):
    missing_parent = not target.parent.exists()
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o755)
    if missing_parent:
        target.parent.chmod(0o755)
    handle, temporary = tempfile.mkstemp(prefix=".journal-update-", dir=target.parent)
    try:
        with os.fdopen(handle, "wb") as output, source.open("rb") as original:
            shutil.copyfileobj(original, output)
            output.flush()
            os.fsync(output.fileno())
        os.chmod(temporary, 0o644)
        os.replace(temporary, target)
    finally:
        Path(temporary).unlink(missing_ok=True)


def install(source, app, previous):
    if source.resolve() == app.resolve() or app.resolve() in previous.resolve().parents:
        raise ValueError("Staging and rollback must be separate from the application")
    entries = manifest(source)
    previous.mkdir(parents=True, mode=0o700, exist_ok=False)
    descriptor = {}
    # Complete the undo information before replacing any application file.
    for name, installed_hash in entries.items():
        target = safe_path(app, name)
        old_hash = digest(target) if target.exists() else None
        descriptor[name] = {"before": old_hash, "installed": installed_hash}
        if old_hash is not None:
            old = safe_path(previous, name)
            old.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(target, old)
    descriptor_path = previous / "rollback.json"
    descriptor_path.write_text(json.dumps(descriptor, indent=2))
    for name in entries:
        atomic_copy(safe_path(source, name), safe_path(app, name))


def rollback(app, previous):
    descriptor = json.loads((previous / "rollback.json").read_text())
    # Check the entire undo set first; an invalid backup must not half-restore code.
    for name, info in descriptor.items():
        target = safe_path(app, name)
        if info["before"] is not None:
            if digest(safe_path(previous, name)) != info["before"]:
                raise ValueError("Rollback source checksum mismatch")
        elif target.exists() and digest(target) != info["installed"]:
            raise ValueError("A new release file was modified since installation")
    for name, info in descriptor.items():
        target = safe_path(app, name)
        if info["before"] is None:
            target.unlink(missing_ok=True)
        else:
            atomic_copy(safe_path(previous, name), target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("validate", "install", "rollback"))
    parser.add_argument("--source", type=Path)
    parser.add_argument("--app", type=Path)
    parser.add_argument("--previous", type=Path)
    args = parser.parse_args()
    if args.action == "validate":
        manifest(args.source)
    elif args.action == "install":
        install(args.source, args.app, args.previous)
    else:
        rollback(args.app, args.previous)
    print("Release file operation completed.")
