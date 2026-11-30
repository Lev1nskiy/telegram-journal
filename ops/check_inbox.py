"""Read-only rollback guard. Run as journal, with the OS interpreter in isolated mode."""
import sqlite3
import sys
from contextlib import closing
from pathlib import Path


def check(root):
    for path in Path(root).glob('journal-*.sqlite3'):
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True)) as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='jr_inbox'").fetchone():
                if db.execute('SELECT count(*) FROM jr_inbox').fetchone()[0]:
                    raise SystemExit('Acknowledged ingress remains. Keep 2.4.2 running until drained; no code-only rollback applied.')


if __name__ == '__main__':
    check(sys.argv[1])
