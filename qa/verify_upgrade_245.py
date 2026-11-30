"""Authentic f44c0e8 profiles -> 2.4.5 -> 2.4.4 -> 2.4.5; synthetic only."""

import argparse, hashlib, json, os, sqlite3, subprocess, sys, tempfile
from pathlib import Path

CREATE = r"""
import sys,time
from pathlib import Path
sys.path.insert(0,sys.argv[1]);import bot_22_experimental as b
root=Path(sys.argv[2]);now=int(time.time())
from unittest.mock import patch
fixture_home=patch('pathlib.Path.home',return_value=root);fixture_home.start()
for owner,chat,suffix in ((11,22,'99'),(33,44,'99-33')):
 path=root/f'journal-{suffix}.sqlite3';key=b.key_for(suffix,path);a=b.open_profile(path,key);s=a.store
 with s.db:
  s.put(owner,'owner');s.put(True,'conn','synthetic');s.put([101],'cursor')
  s.put({'mode':'active','cid':'synthetic','since':now-2,'days':30},'ja_policy',owner,chat);s.put(now-2,'memory_enabled',owner,chat)
  for mid,text in ((1,'Купи молоко'),(2,'Напомни проверить сервер через час')):
   m={'business_connection_id':'synthetic','chat':{'id':chat,'type':'private'},'from':{'id':owner if mid==2 else chat},'message_id':mid,'date':now,'text':text}
   b.handle(s,{'business_message':m},None,None,received_at=now)
  s.db.execute('CREATE TABLE jr_inbox(id INTEGER PRIMARY KEY,data BLOB,received REAL,expires REAL,owner INTEGER,lane BLOB,scope BLOB,control INTEGER,due REAL,attempts INTEGER)')
  s.db.execute('INSERT INTO jr_inbox VALUES (1,?,0,?, ?,?,NULL,0,0,0)',(s.pack({'synthetic':True}),now+1000,owner,b'lane'))
 assert len(s.memory.rows(owner))==2
 a.close()
"""
VERIFY = r"""
import sys
from pathlib import Path
sys.path.insert(0,sys.argv[1]);import bot_22_experimental as b
root=Path(sys.argv[2])
from unittest.mock import patch
fixture_home=patch('pathlib.Path.home',return_value=root);fixture_home.start()
for owner,suffix in ((11,'99'),(33,'99-33')):
 p=root/f'journal-{suffix}.sqlite3';a=b.open_profile(p,b.key_for(suffix,p));s=a.store
 assert s.get('owner')==owner and s.get('cursor')==[101]
 assert len(s.memory.rows(owner))==2 and len(s.memory.pending(owner))==1
 assert s.db.execute('SELECT count(*) FROM jr_inbox').fetchone()[0]==1
 assert s.db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
 a.close()
"""


def snapshot(root, tables=None):
    result = {}
    for path in sorted(root.glob("*.sqlite3")):
        with sqlite3.connect(path) as db:
            names = (
                tables.get(path.name, [])
                if tables
                else [
                    r[0]
                    for r in db.execute(
                        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                    )
                ]
            )
            result[path.name] = {
                n: hashlib.sha256(
                    repr(
                        db.execute('SELECT * FROM "' + n + '" ORDER BY 1').fetchall()
                    ).encode()
                ).hexdigest()
                for n in names
            }
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--baseline-dir", type=Path, required=True)
    a = p.parse_args()
    current = Path(__file__).resolve().parents[1]
    sha = subprocess.check_output(
        ["git", "-C", str(a.baseline_dir), "rev-parse", "HEAD"], text=True
    ).strip()
    assert sha == "f44c0e8dcf81a42925dff6a8d8a60084db692fd7"
    with tempfile.TemporaryDirectory() as f:
        root = Path(f)
        env = {**os.environ, "VOICE_ENABLED": "0"}

        def run(code, source):
            subprocess.run(
                [sys.executable, "-c", code, str(source), str(root)],
                check=True,
                env=env,
            )

        run(CREATE, a.baseline_dir)
        before = snapshot(root)
        keys = {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in (root / ".telegram-journal-keys").glob("*")
        }
        assert len(keys) == 2, "Both actual fixture keys must exist"
        run(VERIFY, current)
        after = snapshot(root, before)
        assert before == after, "Pre-existing encrypted rows changed"
        run(VERIFY, a.baseline_dir)
        run(VERIFY, current)
        assert before == snapshot(root, before)
        assert keys == {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in (root / ".telegram-journal-keys").glob("*")
        }
    print(
        "PASS: authentic f44c0e8; 2 encrypted profiles; original tables, owners, keys, tasks, reminders, queues and cursor unchanged; old-code read and return; SQLite integrity OK"
    )
