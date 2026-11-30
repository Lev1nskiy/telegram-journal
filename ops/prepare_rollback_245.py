"""Run as journal after stopping service, before returning to authentic 2.4.4.

No keys or dynamic Python imports. Retains every task; cancels external voice
jobs and enables preinstalled source cleanup trigger for multi-clause tasks.
"""

from pathlib import Path
import argparse, sqlite3


def prepare(app):
    paths = list(app.glob("journal-*.sqlite3"))
    for folder in app.glob("accounts-*"):
        if folder.is_symlink() or not folder.is_dir():
            raise ValueError("Unsafe profile directory")
        paths += list(folder.glob("journal-*.sqlite3"))
    for path in paths:
        if path.is_symlink() or app.resolve() not in path.resolve().parents:
            raise ValueError("Unsafe profile path")
        with sqlite3.connect(path, timeout=10) as db:
            tables = {
                r[0]
                for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            if "jv_jobs" in tables:
                db.execute("DELETE FROM jv_jobs")
            if "jm_parts" in tables:
                db.execute(
                    "INSERT OR IGNORE INTO jm_sources SELECT source,MIN(task) FROM jm_parts GROUP BY source"
                )
                db.execute("REPLACE INTO jm_meta VALUES ('rollback245',1)")
            if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("SQLite integrity failure")
    print(
        "Pending cloud jobs cancelled; existing tasks and original profile keys retained."
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--app", type=Path, required=True)
    prepare(p.parse_args().app)
