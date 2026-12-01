"""Authentic 2.4.5 -> 2.4.5.1 -> 2.4.5 -> 2.4.5.1, isolated synthetic data."""
import argparse,hashlib,json,sqlite3,subprocess,sys,tempfile
from pathlib import Path

BASE='2b7a9eba5129d65d548d450a46225fe447801f41'
ROOT=Path(__file__).resolve().parents[1]
COMMON=r'''
import sys,time
from pathlib import Path
from unittest.mock import patch
root=Path(sys.argv[2]);app=root/'app';app.mkdir(exist_ok=True)
sys.path.insert(0,sys.argv[1])
fixture_home=patch('pathlib.Path.home',return_value=root);fixture_home.start()
import bot_22_experimental as b
from dataclasses import replace
from voice_asr import VoiceConfig,FreeTierQuotaManager
'''
SEED=COMMON+r'''
now=int(time.time());(app/'.bot-token').write_text('SYNTHETIC-NOT-A-TOKEN')
for owner,chat,ident,path in ((11,22,'99',app/'journal-99.sqlite3'),(33,44,'99-33',app/'accounts-99/journal-99-33.sqlite3')):
 path.parent.mkdir(exist_ok=True)
 a=b.open_profile(path,b.key_for(ident,path));s=a.store;s.voice.root=app
 s.voice.config=replace(VoiceConfig(),enabled=True,verified_at=now,zdr_verified=True)
 with s.db:
  s.put(owner,'owner');s.put(True,'conn','synthetic')
  s.put({'mode':'active','cid':'synthetic','since':now-10,'days':30},'ja_policy',owner,chat)
  s.put(now-10,'memory_enabled',owner,chat);s.put([101],'cursor')
  s.put({'at':now-10,'cid':'synthetic'},'voice_owner',owner,chat)
  s.put({'at':now-10,'cid':'synthetic','mid':0},'voice_peer',owner,chat)
  s.put({'mode':'blocked'},'ja_policy',owner,chat+1000)
  s.put(True,'memory_optout',owner,chat+1000)
  for mid,text in ((1,'Купи продукты'),(2,'Напомни проверить сервер через час'),(10,'synthetic version one')):
   m={'business_connection_id':'synthetic','chat':{'id':chat,'type':'private'},'from':{'id':owner if mid==2 else chat},'message_id':mid,'date':now,'text':text}
   b.handle(s,{'business_message':m},None,None,received_at=now)
  m['edit_date']=now;m['text']='synthetic version two'
  b.handle(s,{'edited_business_message':m},None,None,received_at=now)
  b.handle(s,{'deleted_business_messages':{'business_connection_id':'synthetic','chat':{'id':chat,'type':'private'},'message_ids':[10]}},None,None,received_at=now)
  for mid in (20,21):
   m={'business_connection_id':'synthetic','chat':{'id':chat,'type':'private'},'from':{'id':chat},'message_id':mid,'date':now,
      'voice':{'file_id':'synthetic-file','duration':5,'file_size':100}}
   with patch.dict('os.environ',{'GROQ_API_KEY':'fixture-placeholder'}):s.voice.observe(owner,'business_message',m,now)
  second=s.db.execute('SELECT id FROM jv_jobs ORDER BY id DESC LIMIT 1').fetchone()[0]
  s.voice.finish(second,'COMPLETED')
  s.db.execute('CREATE TABLE IF NOT EXISTS jr_inbox(id INTEGER PRIMARY KEY,data BLOB,received REAL,expires REAL,owner INTEGER,lane BLOB,scope BLOB,control INTEGER,due REAL,attempts INTEGER)')
  s.db.execute('INSERT INTO jr_inbox VALUES (1,?,0,?,?,?,NULL,0,0,0)',(s.pack({'synthetic':True}),now+1000,owner,b'lane'))
 assert len(s.memory.rows(owner))==2 and len(s.memory.pending(owner))==1
 a.close()
q=FreeTierQuotaManager(app/'voice-control.sqlite3',VoiceConfig());assert q.reserve(5,now)[0];q.close()
'''
VERIFY=COMMON+r'''
for owner,chat,ident,path in ((11,22,'99',app/'journal-99.sqlite3'),(33,44,'99-33',app/'accounts-99/journal-99-33.sqlite3')):
 a=b.open_profile(path,b.key_for(ident,path));s=a.store
 assert s.get('owner')==owner and s.get('cursor')==[101]
 assert len(s.memory.rows(owner))==2 and len(s.memory.pending(owner))==1
 assert s.archive.policy(owner,chat+1000)['mode']=='blocked'
 assert s.db.execute('SELECT count(*) FROM jr_inbox').fetchone()[0]==1
 assert s.db.execute('PRAGMA integrity_check').fetchone()==('ok',)
 assert not s.db.execute('PRAGMA foreign_key_check').fetchall()
 a.close()
'''
MIGRATE=COMMON+"\nfrom ops.migrate_2451 import migrate\nassert migrate(app)==2\n"
ROLLBACK=COMMON+"\nfrom ops.prepare_rollback_2451 import prepare\nassert prepare(app)==(2,2)\n"


def snapshot(root):
 result={}
 for p in sorted((root/'app').rglob('*.sqlite3')):
  with sqlite3.connect(p) as db:
   tables=[r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
   result[str(p.relative_to(root))]={n:db.execute('SELECT * FROM "'+n+'" ORDER BY 1').fetchall() for n in tables}
 return result


def unchanged(original,after,*,rollback=False):
 for path,tables in original.items():
  for name,rows in tables.items():
   current=after[path][name]
   if name=='state':
    values={r[0]:r for r in current}
    assert all(values.get(r[0])==r for r in rows),'Original encrypted state changed'
    assert len(current)==len(rows)+1,'Only one new admission boundary expected'
   elif name=='jv_jobs' and rollback:
    old={r[0]:r for r in rows}
    for row in current:
     prior=old[row[0]]
     if prior[3] in ('PENDING','PROCESSING','WAITING_FOR_QUOTA','TRANSCRIBED'):
      assert row[:3]==prior[:3] and row[3]=='CANCELLED' and row[4:6]==prior[4:6] and row[6]==0
     else:assert row==prior,'Terminal job changed'
   elif name=='vq_slots' and rollback:
    assert len(current)<=len(rows)
   else:assert rows==current,(path,name,'pre-existing data changed')


def main():
 p=argparse.ArgumentParser();p.add_argument('--baseline-dir',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
 assert subprocess.check_output(['git','-C',str(a.baseline_dir),'rev-parse','HEAD'],text=True).strip()==BASE
 with tempfile.TemporaryDirectory() as folder:
  root=Path(folder)
  def run(code,source):subprocess.run([sys.executable,'-c',code,str(source),str(root)],check=True,capture_output=True,text=True)
  run(SEED,a.baseline_dir);before=snapshot(root)
  keys={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (root/'.telegram-journal-keys').glob('*.key')}
  assert len(keys)==2
  run(MIGRATE,ROOT);run(VERIFY,ROOT);unchanged(before,snapshot(root))
  first=snapshot(root);run(MIGRATE,ROOT);assert first==snapshot(root),'Migration not idempotent'
  run(ROLLBACK,ROOT);run(VERIFY,a.baseline_dir);unchanged(before,snapshot(root),rollback=True)
  run(MIGRATE,ROOT);run(VERIFY,ROOT);unchanged(before,snapshot(root),rollback=True)
  assert keys=={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (root/'.telegram-journal-keys').glob('*.key')}
 report={'format':1,'baseline_sha':BASE,'profiles':2,'actual_key_files':2,'migration':'PASS','migration_idempotence':'PASS',
         'rollback_old_code_read_and_return':'PASS','encrypted_data_and_owner_binding':'PASS','quota_reservations':'PASS',
         'archive_refusals_retention_inbox_outbox_cursor':'PASS','terminal_voice_states':'PASS',
         'rollback_active_voice_jobs':'2 CANCELLED; not erased','new_state_records':'one live-admission time boundary/profile',
         'production_database':'NOT RUN; synthetic copies only','synthetic_only':True}
 a.output.write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report))


if __name__=='__main__':main()
