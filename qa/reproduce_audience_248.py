"""Воспроизведение дефекта старого профиля без повторного /start; без Telegram."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time
from types import SimpleNamespace


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    sys.path.insert(0, str(args.source.resolve()))
    from journal_broadcast import profile_facts
    owner = 501
    values = {("owner",): owner, ("jn_connections",): ["synthetic-active"],
              ("conn", "synthetic-active"): True,
              ("jn_connection", "synthetic-active"): {
                  "id": "synthetic-active", "user": {"id": owner}, "user_chat_id": owner,
                  "is_enabled": True, "date": int(time.time()) - 86400,
                  "observed_at": int(time.time())}}
    store = SimpleNamespace(get=lambda *key: values.get(key))
    before = profile_facts(SimpleNamespace(store=store), "updates")["eligible"]
    values[("broadcast_started", owner)] = True
    after = profile_facts(SimpleNamespace(store=store), "updates")["eligible"]
    report = {"format": 1, "source_commit": subprocess.check_output(
        ["git", "-C", str(args.source), "rev-parse", "HEAD"], text=True).strip(),
        "synthetic_only": True, "legacy_profile_without_new_start": bool(before),
        "same_profile_after_start_marker": bool(after),
        "defect_reproduced": not before and after, "telegram_requests": 0}
    report["source_sha256"] = {name: hashlib.sha256((args.source / name).read_bytes()).hexdigest()
        for name in ("journal_broadcast.py", "broadcast_audience.py") if (args.source / name).is_file()}
    report["source_modified_from_commit"] = subprocess.run(["git", "-C", str(args.source), "diff", "--quiet", "HEAD", "--",
        "journal_broadcast.py", "broadcast_audience.py"], capture_output=True).returncode != 0
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(report))


if __name__ == "__main__":
    main()
