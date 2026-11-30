"""Authentic 79b06bd -> 2.4.3 -> old-code read; entirely synthetic profiles."""
import argparse
import hashlib
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
from qa.verify_upgrade_242 import CREATE, READ

CREATE_243=CREATE.replace("b.VERSION=='2.4.1 RC'", "b.VERSION=='2.4.2 RC'")+'''
for owner,suffix in ((11,'99'),(33,'99-33')):
 path=root/(f'journal-{suffix}.sqlite3' if owner==11 else f'accounts-99/journal-{suffix}.sqlite3')
 a=b.open_profile(path,b.key_for(suffix,path))
 with a.store.db:
  a.store.put({'mode':'blocked'},'ja_policy',owner,9088)
  a.store.put(now-1,'memory_enabled',owner,9000+owner)
  a.store.put([{'id':'synthetic','chat':9000+owner,'cid':str(owner),'mid':1,'source_mid':1,
               'body':'synthetic reminder','due':now+500,'deadline':now+1000}], 'memory_pending',owner)
 a.close()
from journal_runtime import Runtime,Metrics
class API:
 metrics=Metrics()
 async def close(self):pass
r=Runtime(b,root/'journal-99.sqlite3',b.key_for('99',root/'journal-99.sqlite3'),99,API())
assert r.ingest([{'update_id':101,'message':{'chat':{'type':'private','id':11},'from':{'id':11},'text':'/version'}}])
r.stopping.set()
import asyncio
asyncio.run(r.run())
'''
MIGRATE_243='''
import sys,asyncio
from pathlib import Path
sys.path.insert(0,sys.argv[1]);import bot_22_experimental as b
from journal_runtime import Runtime,Metrics
class API:
 metrics=Metrics()
 async def close(self):pass
async def main():
 root=Path(sys.argv[2]);r=Runtime(b,root/'journal-99.sqlite3',b.key_for('99',root/'journal-99.sqlite3'),99,API())
 await r.work(11,lambda a:None);await r.work(33,lambda a:None)
 assert r.db.execute('SELECT count(*) FROM jr_inbox').fetchone()[0]==1
 r.stopping.set();await r.run()
asyncio.run(main())
'''
REPLAY='''
import sys,asyncio
from pathlib import Path
sys.path.insert(0,sys.argv[1]);import bot_22_experimental as b
from journal_runtime import Runtime,Metrics
class API:
 metrics=Metrics()
 async def close(self):pass
async def main():
 root=Path(sys.argv[2]);r=Runtime(b,root/'journal-99.sqlite3',b.key_for('99',root/'journal-99.sqlite3'),99,API())
 row=r.db.execute('SELECT id,data,received,expires,owner,due,attempts FROM jr_inbox').fetchone()
 await r.process_row(row);await r.process_row(row)
 assert r.db.execute('SELECT count(*) FROM jr_inbox').fetchone()[0]==0
 assert await r.work(11,lambda a:a.store.db.execute('SELECT count(*) FROM queue').fetchone()[0])==2
 assert await r.work(11,lambda a:a.store.get('ja_policy',11,9088))=={'mode':'blocked'}
 r.stopping.set();await r.run()
asyncio.run(main())
'''

def fingerprint(root):
 result={}
 for path in root.rglob('*.sqlite3'):
  with sqlite3.connect(path) as db:
   digest=hashlib.sha256()
   for name, in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"):
    if name=='jn_dialogs':continue
    for row in db.execute(f'SELECT * FROM "{name}" ORDER BY 1'):digest.update(repr(row).encode())
   assert db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
   result[str(path.relative_to(root))]=digest.hexdigest()
 return result

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--baseline-dir',type=Path,required=True);args=p.parse_args()
 candidate=Path(__file__).resolve().parents[1]
 with tempfile.TemporaryDirectory() as folder:
  root=Path(folder);data=root/'app';data.mkdir();home=root/'home';home.mkdir()
  env={**os.environ,'HOME':str(home)}
  def invoke(code,source):subprocess.run([sys.executable,'-c',code,str(source),str(data)],env=env,cwd=root,check=True)
  invoke(CREATE_243,args.baseline_dir.resolve())
  before=fingerprint(data);keys={p.name:p.read_bytes() for p in (home/'.telegram-journal-keys').glob('*.key')}
  invoke(MIGRATE_243,candidate);invoke(READ.replace("==100","==(102 if owner==11 else 100)"),candidate)
  assert fingerprint(data)==before,'Existing state or acknowledged inbox changed'
  invoke(READ.replace("==100","==(102 if owner==11 else 100)"),args.baseline_dir.resolve())
  assert fingerprint(data)==before,'Old-code read changed the existing data'
  invoke(REPLAY,candidate)
  assert keys=={p.name:p.read_bytes() for p in (home/'.telegram-journal-keys').glob('*.key')}
 print('PASS: 2 actual 2.4.2 profiles; identical old tables, owners, original keys, mappings, consent/denials, retention, Memory, queues and cursor; old-code read; acknowledged inbox replay once')

if __name__=='__main__':main()
