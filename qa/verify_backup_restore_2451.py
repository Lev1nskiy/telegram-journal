"""Real age encrypt/decrypt and restore of disposable synthetic Journal data."""
import argparse,hashlib,json,sqlite3,subprocess,sys,tarfile,tempfile
from pathlib import Path
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import bot_22_experimental as bot
from ops.backup_application import snapshot,verify_key,encrypt_bundle
from voice_asr import VoiceConfig,FreeTierQuotaManager


def main():
 p=argparse.ArgumentParser();p.add_argument('--age-bin',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
 age=a.age_bin/'age';keygen=a.age_bin/'age-keygen'
 version=subprocess.check_output([str(age),'--version'],text=True).strip()
 with tempfile.TemporaryDirectory() as folder:
  root=Path(folder);app=root/'app';app.mkdir();now=__import__('time').time()
  with patch('pathlib.Path.home',return_value=root):
   dbfile=app/'journal-99.sqlite3';key=bot.key_for('99',dbfile);account=bot.open_profile(dbfile,key)
  with account.store.db:
   s=account.store;s.put(11,'owner');s.put(True,'conn','synthetic')
   m={'business_connection_id':'synthetic','chat':{'id':22,'type':'private'},'from':{'id':22},'message_id':1,'date':int(now),'text':'Проверь тестовый сервер'}
   bot.handle(s,{'business_message':m},None,None,received_at=now)
  account.close()
  quota=app/'voice-control.sqlite3';q=FreeTierQuotaManager(quota,VoiceConfig());q.reserve(5,now);q.close()
  (app/'.bot-token').write_text('SYNTHETIC-NOT-A-TOKEN')
  config=root/'voice.env';config.write_text('GROQ_API_KEY=fixture-placeholder\nVOICE_ENABLED=1\n')
  keyfile=root/'.telegram-journal-keys/99.key';copy=root/'snapshot.sqlite3';snapshot(dbfile,copy)
  checked=verify_key(copy,keyfile)
  quota_copy=root/'quota.sqlite3';snapshot(quota,quota_copy)
  age_key=root/'age-test.key'
  subprocess.run([str(keygen),'-o',str(age_key)],check=True,capture_output=True)
  recipient=subprocess.check_output([str(keygen),'-y',str(age_key)],text=True).strip()
  encrypted=root/'backup.tar.gz.age'
  with patch('ops.backup_application.shutil.which',return_value=str(age)):
   encrypt_bundle(app,[(dbfile,copy,keyfile),(quota,quota_copy,None)],[config],encrypted,recipient,{'synthetic_only':True})
  decrypted=root/'backup.tar.gz'
  subprocess.run([str(age),'-d','-i',str(age_key),'-o',str(decrypted),str(encrypted)],check=True,capture_output=True)
  restored=root/'restored';restored.mkdir()
  with tarfile.open(decrypted,'r:gz') as bundle:
   for member in bundle.getmembers():
    path=Path(member.name)
    assert not path.is_absolute() and '..' not in path.parts and member.isfile()
   bundle.extractall(restored,filter='data')
  restored_key=(restored/'keys/99.key').read_bytes();assert restored_key==key
  restored_account=bot.open_profile(restored/'app/journal-99.sqlite3',restored_key)
  assert restored_account.store.get('owner')==11
  assert len(restored_account.store.memory.rows(11))==1
  assert restored_account.store.db.execute('PRAGMA integrity_check').fetchone()==('ok',)
  restored_account.close()
  with sqlite3.connect(restored/'app/voice-control.sqlite3') as db:assert db.execute('SELECT count(*) FROM vq_reservations').fetchone()[0]==1
  assert (restored/'app/.bot-token').read_text()=='SYNTHETIC-NOT-A-TOKEN'
  assert (restored/'system'/str(config).lstrip('/')).read_bytes()==config.read_bytes()
  report={'format':1,'real_age_version':version,'synthetic_only':True,'snapshot':'PASS','encryption_decryption':'PASS',
          'profile_restore_original_key_and_owner':'PASS','task_restore':'PASS','quota_restore':'PASS',
          'configuration_restore':'PASS','encrypted_records_verified':checked,'encrypted_bytes':encrypted.stat().st_size,
          'production_backup':'NOT RUN'}
 a.output.write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report))


if __name__=='__main__':main()
