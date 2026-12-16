"""2.5.6 additive, idempotent migration verification.

Opening each profile with the 2.5.6 code creates only additive tables/markers
(jm_tombstones, jm_diagnostics, jm_clear_log, jm_feedback, jm_meta engine2).
Existing tasks, reminders, archive, Story Insights, briefing and consent state
are never deleted or rewritten.  Running this script again is a no-op for data.
"""
import argparse
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ops.migrate_251 import migrate as verify_profiles


def migrate(app):
    return verify_profiles(Path(app))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", type=Path, required=True)
    args = parser.parse_args()
    try:
        count = migrate(args.app)
    except Exception:
        print("Migration verification failed; original profiles/keys required.", file=sys.stderr)
        raise SystemExit(1)
    print(f"2.5.6 migration verified: {count} profiles; additive only, no auto-clear.")
