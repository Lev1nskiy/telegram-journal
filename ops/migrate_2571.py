"""2.5.7.1 idempotent migration / consistency verification.

2.5.7.1 is a search relevance hotfix without destructive schema changes.  It
reuses the additive 2.5.6.1 reconciliation (which calls the additive 2.5.6
migration) and verifies every profile/key without deleting or rewriting user
archive, tasks, settings, feedback, Story Insights or consents.  Both direct
paths 2.5.6.2 -> 2.5.7.1 and 2.5.7 -> 2.5.7.1 preserve data.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ops.migrate_2561 import migrate as migrate_2561


def migrate(app):
    return migrate_2561(Path(app))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = migrate(args.app)
    except Exception:
        print("2.5.7.1 migration verification failed; original profiles/keys required.", file=sys.stderr)
        raise SystemExit(1)
    print(
        f"2.5.7.1 migration verified: {result['profiles']} profiles, "
        f"active tasks preserved: {result['active_tasks']}; additive only, no auto-clear."
    )
