"""Authentic 2.4.3 -> 2.4.4 -> old-code delivery -> 2.4.4, synthetic only."""

import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from qa.verify_upgrade_243 import CREATE_243, MIGRATE_243, fingerprint

VERIFY = """
import sys,time
from pathlib import Path
sys.path.insert(0,sys.argv[1]);import bot_22_experimental as b
root=Path(sys.argv[2])
for owner,suffix in ((11,'99'),(33,'99-33')):
 path=root/(f'journal-{suffix}.sqlite3' if owner==11 else f'accounts-99/journal-{suffix}.sqlite3')
 a=b.open_profile(path,b.key_for(suffix,path));s=a.store
 assert s.get('owner')==owner
 assert s.get('cursor')[0]==(102 if owner==11 else 100)
 assert s.archive.version(1)['message_text']=='synthetic-'+str(owner)
 assert s.get('ja_policy',owner,9088)=={'mode':'blocked'}
 [pending]=s.memory.pending(owner);assert pending['id']=='synthetic';assert pending['body']=='synthetic reminder'
 assert s.db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
 a.close()
"""
DELIVER_OLD = """
import sys,time
from pathlib import Path
sys.path.insert(0,sys.argv[1]);import bot_22_experimental as b
root=Path(sys.argv[2]);path=root/'journal-99.sqlite3';a=b.open_profile(path,b.key_for('99',path));s=a.store
with s.db:s.memory.save(11,[])
a.close()
"""
CHECK_RETURN = """
import sys
from pathlib import Path
sys.path.insert(0,sys.argv[1]);import bot_22_experimental as b
root=Path(sys.argv[2]);path=root/'journal-99.sqlite3';a=b.open_profile(path,b.key_for('99',path));s=a.store
assert s.memory.pending(11)==[]
assert s.memory.rows(11)[0]['status']=='CANCELLED'
assert s.get('owner')==11
assert s.db.execute('SELECT count(*) FROM jr_inbox').fetchone()[0]==1
a.close()
"""


def legacy_fingerprint(root):
    # New additive tables are allowed; all pre-existing rows must stay byte-identical.
    import sqlite3, hashlib

    result = {}
    for path in root.rglob("*.sqlite3"):
        with sqlite3.connect(path) as db:
            digest = hashlib.sha256()
            for (name,) in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            ):
                if name.startswith("jm_"):
                    continue
                for row in db.execute(f'SELECT * FROM "{name}" ORDER BY 1'):
                    digest.update(repr(row).encode())
            result[str(path.relative_to(root))] = digest.hexdigest()
    return result


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--baseline-dir", type=Path, required=True)
    args = p.parse_args()
    candidate = Path(__file__).resolve().parents[1]
    baseline = args.baseline_dir.resolve()
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        data = root / "app"
        data.mkdir()
        home = root / "home"
        home.mkdir()
        env = {**os.environ, "HOME": str(home)}

        def run(code, source):
            subprocess.run(
                [sys.executable, "-c", code, str(source), str(data)],
                cwd=root,
                env=env,
                check=True,
            )

        run(
            CREATE_243.replace("b.VERSION=='2.4.2 RC'", "b.VERSION=='2.4.3 RC'"),
            baseline,
        )
        before = legacy_fingerprint(data)
        keys = {str(p.relative_to(home)): p.read_bytes() for p in home.rglob("*.key")}
        run(MIGRATE_243, candidate)
        run(VERIFY, candidate)
        assert before == legacy_fingerprint(data), (
            "Pre-existing encrypted data changed during migration"
        )
        run(VERIFY, baseline)
        assert before == legacy_fingerprint(data)
        run(DELIVER_OLD, baseline)
        run(CHECK_RETURN, candidate)
        assert keys == {
            str(p.relative_to(home)): p.read_bytes() for p in home.rglob("*.key")
        }
    print(
        "PASS: authentic 3b3fbfc, 2 profiles; byte-identical old tables, original keys/owners, archive/denials/queues/cursor/inbox/Memory; old-code read; rollback consumption reconciled without resend"
    )


if __name__ == "__main__":
    main()
