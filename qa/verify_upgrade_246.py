"""Both authentic code baselines -> 2.4.6 -> code rollback -> reupgrade on synthetic SQLite."""
import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from qa import verify_upgrade_2452 as base

ROOT=Path(__file__).resolve().parents[1]
BASES={'2.4.5.1':'ebf1f93da7a56225943f50095ae2adcd8c7065e4','2.4.5.2':'636a20cb88a427b392017191150339fd00016f6a'}


def main():
    p=argparse.ArgumentParser();p.add_argument('--baseline-2451',type=Path,required=True);p.add_argument('--baseline-2452',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    results=[]
    for version,source in (('2.4.5.1',a.baseline_2451),('2.4.5.2',a.baseline_2452)):
        assert subprocess.check_output(['git','-C',str(source),'rev-parse','HEAD'],text=True).strip()==BASES[version]
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            def run(code,where):
                result=subprocess.run([sys.executable,'-c',code,str(where),str(root)],capture_output=True,text=True)
                if result.returncode:raise RuntimeError(result.stderr[-5000:])
            run(base.SEED,source);before=base.snapshot(root)
            keys={f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in (root/'.telegram-journal-keys').glob('*.key')}
            migrate=base.COMMON+'\nfrom ops.migrate_246 import migrate\nassert migrate(app)==2\n'
            run(migrate,ROOT);run(base.VERIFY,ROOT);base.unchanged(before,base.snapshot(root))
            first=base.snapshot(root);run(migrate,ROOT);assert first==base.snapshot(root)
            ui=base.COMMON+'''\nfor owner,ident,path in ((11,'99',app/'journal-99.sqlite3'),(33,'99-33',app/'accounts-99/journal-99-33.sqlite3')):
 a=b.open_profile(path,b.key_for(ident,path));s=a.store
 with s.db:
  s.ui.command(owner,'/settings');s.ui.command(owner,'/tasks')
  s.put('inline','notification_display_mode',owner)
 assert s.db.execute('SELECT count(*) FROM ju_sessions').fetchone()[0]==2
 a.close()
'''
            run(ui,ROOT)
            rollback=base.COMMON+'\nfrom ops.prepare_rollback_246 import prepare\nassert prepare(app)[0]==2\n'
            run(rollback,ROOT);run(base.VERIFY,source)
            verify_ui=base.COMMON+'''\nfor owner,ident,path in ((11,'99',app/'journal-99.sqlite3'),(33,'99-33',app/'accounts-99/journal-99-33.sqlite3')):
 a=b.open_profile(path,b.key_for(ident,path));s=a.store
 assert s.ui.mode(owner)=='inline'
 assert s.db.execute('SELECT count(*) FROM ju_sessions').fetchone()[0]==0
 assert all('_journal_ui' not in s.unpack(row[0])[1] for row in s.db.execute('SELECT job FROM queue'))
 assert s.db.execute('PRAGMA integrity_check').fetchone()==('ok',)
 a.close()
'''
            run(migrate,ROOT);run(verify_ui,ROOT);run(base.VERIFY,ROOT)
            assert keys=={f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in (root/'.telegram-journal-keys').glob('*.key')}
            results.append({'baseline':version,'sha':BASES[version],'profiles':2,'migration':'PASS','idempotent':'PASS','original_owner_keys_tasks_archive_inbox_quota':'PASS','rollback_read_old_code':'PASS','reupgrade_ui_preferences':'PASS','transient_ui_removed':'PASS'})
    a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_text(json.dumps({'result':'PASS','real_server':'NOT_TOUCHED','cases':results},indent=2)+'\n')
    print('PASS: both authentic baselines, original data/keys preserved, UI-aware rollback and reupgrade')

if __name__=='__main__':main()
