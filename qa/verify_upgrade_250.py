"""Подлинная 2.4.8 → 2.5.0 → 2.4.8 → 2.5.0, реальные SQLite/Fernet/ключи."""
import argparse
import base64
import hashlib
import hmac
import json
from pathlib import Path
import subprocess
import sys
import tempfile
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from qa import verify_upgrade_2452 as fixtures
from qa.verify_upgrade_248 import EXTRA_SEED,snapshot

BASELINE='495ae861b228b8e67467dfb6037b2fac3e10bc11'
NEW=fixtures.COMMON+r'''
for owner,chat,ident,path in ((11,22,'99',app/'journal-99.sqlite3'),(33,44,'99-33',app/'accounts-99/journal-99-33.sqlite3')):
 a=b.open_profile(path,b.key_for(ident,path));s=a.store;now=int(time.time())
 with s.db:
  m={'business_connection_id':'conn-'+str(owner),'chat':{'id':chat,'type':'private'},'from':{'id':chat},'message_id':40,'date':now,'text':'Купи новый рюкзак'}
  b.handle(s,{'business_message':m},None,None,received_at=now)
  m={**m,'message_id':41,'voice':{'file_id':'synthetic-voice','duration':5}};m.pop('text')
  b.handle(s,{'business_message':m},None,None,received_at=now)
  assert s.search.index.record_transcript(owner,m,'Синтетическая разрешённая расшифровка','GOOD',now)
 assert len(s.memory.rows(owner))>=3
 a.close()
'''
VERIFY_NEW=fixtures.COMMON+r'''
for owner,chat,ident,path in ((11,22,'99',app/'journal-99.sqlite3'),(33,44,'99-33',app/'accounts-99/journal-99-33.sqlite3')):
 a=b.open_profile(path,b.key_for(ident,path));s=a.store
 assert s.get('owner')==owner and s.get('cursor')==[101]
 assert len(s.memory.rows(owner))>=3
 assert s.archive.policy(owner,chat+1000)['mode']=='blocked'
 assert s.db.execute('SELECT count(*) FROM jr_inbox').fetchone()[0]==1
 assert s.db.execute('PRAGMA integrity_check').fetchone()==('ok',)
 assert not s.db.execute('PRAGMA foreign_key_check').fetchall()
 assert s.db.execute('SELECT count(*) FROM js_transcripts').fetchone()[0]==1
 if getattr(s.search,'deep',False):
  assert s.search.index.read_source(s.db.execute('SELECT version FROM js_transcripts').fetchone()[0])['transcript']=='Синтетическая разрешённая расшифровка'
 a.close()
'''


def compare(before,after,root,*,allow_new=False):
    """Игнорируется только восстанавливаемый индекс и его собственный cursor/state."""
    for name,tables in before.items():
        ident=Path(name).stem.removeprefix('journal-')
        if ident=='voice-control':
            assert tables==after[name]
            continue
        key=(root/'.telegram-journal-keys'/(ident+'.key')).read_bytes()
        index_key=hmac.digest(base64.urlsafe_b64decode(key),b'index-v1','sha256')
        transient={hmac.digest(index_key,json.dumps((k,)).encode(),'sha256') for k in
                   ('js_model','js_cursor','js_state','js_discovered','js_error','js_rebuild_requested','js_updated')}
        for table,rows in tables.items():
            if table in ('js_documents','js_jobs'):continue
            current=after[name][table]
            if table=='state':
                left=[r for r in rows if r[0] not in transient]
                right=[r for r in current if r[0] not in transient]
                if allow_new:
                    values={r[0]:r for r in right};assert all(values.get(r[0])==r for r in left)
                else:assert left==right,(name,table,'encrypted state changed')
            else:assert rows==current,(name,table,'authoritative data changed')


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--baseline-dir',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    assert subprocess.check_output(['git','-C',str(a.baseline_dir),'rev-parse','HEAD'],text=True).strip()==BASELINE
    with tempfile.TemporaryDirectory() as folder:
        root=Path(folder)
        def run(code,source):
            result=subprocess.run([sys.executable,'-c',code,str(source),str(root)],capture_output=True,text=True)
            if result.returncode:raise RuntimeError(result.stderr[-5000:])
        run(fixtures.SEED.replace("'synthetic'","'conn-'+str(owner)")+EXTRA_SEED,a.baseline_dir)
        original=snapshot(root)
        keys={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (root/'.telegram-journal-keys').glob('*.key')}
        migrate=fixtures.COMMON+'\nfrom ops.migrate_250 import migrate\nassert migrate(app)==2\n'
        run(migrate,ROOT);run(fixtures.VERIFY,ROOT)
        compare(original,snapshot(root),root,allow_new=True)
        first=snapshot(root);run(migrate,ROOT);assert first==snapshot(root),'Repeated migration changed data'
        run(NEW,ROOT);run(VERIFY_NEW,ROOT)
        with_new=snapshot(root)
        run(fixtures.COMMON+'\nfrom ops.prepare_rollback_250 import prepare\nassert prepare(app)[0]==2\n',ROOT)
        run(VERIFY_NEW,a.baseline_dir)
        compare(with_new,snapshot(root),root)
        run(migrate,ROOT);run(VERIFY_NEW,ROOT)
        compare(with_new,snapshot(root),root)
        assert keys=={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (root/'.telegram-journal-keys').glob('*.key')}
    report=dict(format=1,result='PASS',baseline=BASELINE,profiles=2,actual_keys=2,
        migration='PASS',repeat_migration='PASS',new_messages_tasks_transcripts_before_rollback='PASS',
        rollback_old_code_read='PASS',reupgrade='PASS',original_encrypted_state_archive_tasks_voice_quota_broadcast_history='PASS',
        derived_index='discarded/rebuildable; original transcripts retained',telegram_requests=0,production='NOT_TOUCHED')
    a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_bytes((json.dumps(report,indent=2)+'\n').encode());print(json.dumps(report))


if __name__=='__main__':main()
