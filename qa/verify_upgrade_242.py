"""Actual 2.4.1 -> 2.4.2 migration and old-code read, synthetic data only."""
import argparse
import hashlib
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile

CREATE = '''
import sys,time,sqlite3
from pathlib import Path
sys.path.insert(0,sys.argv[1])
import bot_22_experimental as b
assert b.VERSION=='2.4.1 RC'
from journal_accounts import Accounts,Account
root=Path(sys.argv[2]);now=int(time.time())
for owner,suffix in ((11,'99'),(33,'99-33')):
 path=root/(f'journal-{suffix}.sqlite3' if owner==11 else f'accounts-99/journal-{suffix}.sqlite3')
 path.parent.mkdir(parents=True,exist_ok=True)
 key=b.key_for(suffix,path);a=b.open_profile(path,key)
 s=a.store
 with s.db:
  s.put(owner,'owner');s.put(True,'conn',str(owner))
  s.put({'mode':'active','cid':str(owner),'since':now-1,'days':7},'ja_policy',owner,9000+owner)
  s.put([100,now],'cursor')
  s.put({'messages':500,'hours':72},'memory_context',owner,9000+owner)
  a.store.archive.capture(owner,a.store.archive.scope(owner,9000+owner),'business_message',
    {'message_id':1,'date':now,'business_connection_id':str(owner),'chat':{'id':9000+owner,'type':'private'},
     'from':{'id':9000+owner},'text':'synthetic-'+str(owner)},
    s.get('ja_policy',owner,9000+owner),now)
  boundary=s.archive.queue_boundary();s.say(owner,'synthetic pending')
  s.archive.tag(boundary,s.archive.scope(owner,9000+owner),now+1000)
 if owner==11:
  primary=a
 else:a.close()
accounts=Accounts(primary.store,primary,None,b.handle,b.ApiError,b.UPDATES[2:])
with primary.store.db: primary.store.db.execute('INSERT OR IGNORE INTO journal_accounts VALUES (33,0)')
accounts.close()
'''

READ = '''
import sys,sqlite3
from pathlib import Path
sys.path.insert(0,sys.argv[1]);import bot_22_experimental as b
root=Path(sys.argv[2])
for owner,suffix in ((11,'99'),(33,'99-33')):
 path=root/(f'journal-{suffix}.sqlite3' if owner==11 else f'accounts-99/journal-{suffix}.sqlite3')
 a=b.open_profile(path,b.key_for(suffix,path));s=a.store
 assert s.get('owner')==owner
 assert s.get('cursor')[0]==100
 assert s.get('ja_policy',owner,9000+owner)['mode']=='active'
 assert s.get('memory_context',owner,9000+owner)['messages']==500
 assert s.db.execute('SELECT count(*) FROM queue').fetchone()[0]==1
 assert s.archive.version(1)['message_text']=='synthetic-'+str(owner)
 assert s.db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
 a.close()
'''

MIGRATE = '''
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
 r.stopping.set();await r.run()
asyncio.run(main())
'''


def fingerprint(root):
    results={}
    for path in root.rglob('*.sqlite3'):
        with sqlite3.connect(path) as db:
            digest=hashlib.sha256()
            for table in ('state','queue','ja_messages','ja_versions','ja_queue','ja_cache','ja_delivery','journal_accounts','journal_connections'):
                if db.execute('SELECT 1 FROM sqlite_master WHERE type="table" AND name=?',(table,)).fetchone():
                    for row in db.execute(f'SELECT * FROM {table} ORDER BY 1'):
                        digest.update(repr(row).encode())
            results[str(path.relative_to(root))]=digest.hexdigest()
    return results


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--baseline-dir',type=Path,required=True);args=parser.parse_args()
    candidate=Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as folder:
        root=Path(folder);data=root/'app';data.mkdir();home=root/'home';home.mkdir()
        env={**os.environ,'HOME':str(home)}
        def invoke(code,source):
            subprocess.run([sys.executable,'-c',code,str(source),str(data)],env=env,cwd=root,check=True)
        invoke(CREATE,args.baseline_dir.resolve())
        before=fingerprint(data);keys={p.name:p.read_bytes() for p in (home/'.telegram-journal-keys').glob('*.key')}
        invoke(MIGRATE,candidate);invoke(READ,candidate)
        assert fingerprint(data)==before,'Existing encrypted state changed'
        invoke(READ,args.baseline_dir.resolve())
        assert fingerprint(data)==before,'Code rollback changed existing state'
        assert keys=={p.name:p.read_bytes() for p in (home/'.telegram-journal-keys').glob('*.key')}
    print('PASS: two actual 2.4.1 profiles, distinct original keys, consent, cursor, encrypted rows, pending queues, Memory settings and old-code read')

if __name__=='__main__':main()
