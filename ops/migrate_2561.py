"""2.5.6.1 additive, idempotent consistency reconciliation.

Calls the 2.5.6 additive migration and ensures the legacy ``memory_pending``
projection is rebuilt from the single authoritative active-task list.  It
never deletes, recreates or clears user tasks, archive, settings, Story data,
consents or morning greetings.  Accounts previously affected by the 2.5.6 RC
bulk-action display defect become consistent immediately because every active
view now derives from status + deadline + access; this reconciliation also
repairs stale pending projections without requiring users to clear tasks again.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ops.migrate_2451 import databases
from ops.migrate_256 import migrate as migrate_256


def migrate(app):
    app = Path(app)
    count = migrate_256(app)
    import bot_22_experimental as bot
    reconciled = 0
    active_total = 0
    for path, ident in databases(app):
        key_path = Path.home() / ".telegram-journal-keys" / (ident + ".key")
        if not key_path.is_file() or key_path.is_symlink():
            raise ValueError("Original key required")
        original = key_path.read_bytes()
        account = bot.open_profile(path, original)
        try:
            store = account.store
            owner = store.get("owner")
            if type(owner) is not int:
                raise ValueError("Owner missing")
            state = store.memory.reconcile_task_state(owner)
            active_total += state["active"]
            reconciled += 1
            if store.db.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                raise ValueError("Integrity failed")
            if store.db.execute("PRAGMA foreign_key_check").fetchall():
                raise ValueError("Foreign key failure")
        finally:
            account.close()
        if key_path.read_bytes() != original:
            raise ValueError("Key changed")
    if reconciled != count:
        raise ValueError("Profile count mismatch")
    return {"profiles": reconciled, "active_tasks": active_total}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = migrate(args.app)
    except Exception:
        print("2.5.6.1 reconciliation failed; original profiles/keys required.", file=sys.stderr)
        raise SystemExit(1)
    print(
        f"2.5.6.1 migration verified: {result['profiles']} profiles, "
        f"active tasks preserved: {result['active_tasks']}; additive only, no auto-clear."
    )
