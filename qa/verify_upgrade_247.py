"""Authentic 2.4.6 -> additive migration -> old-code read -> reupgrade, synthetic data."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from qa import verify_upgrade_2452 as base
BASE='996471ed245d709ec61c20b7510de46059fe1c7a'


def main():
 p=argparse.ArgumentParser();p.add_argument('--baseline-dir',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
 assert subprocess.check_output(['git','-C',str(a.baseline_dir),'rev-parse','HEAD'],text=True).strip()==BASE
 with tempfile.TemporaryDirectory() as tmp:
  root=Path(tmp)
  def run(code,source):
   result=subprocess.run([sys.executable,'-c',code,str(source),str(root)],capture_output=True,text=True)
   if result.returncode:raise RuntimeError(result.stderr[-4000:])
  run(base.SEED,a.baseline_dir);before=base.snapshot(root)
  keys={f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in (root/'.telegram-journal-keys').glob('*.key')}
  migration=base.COMMON+'\nfrom ops.migrate_247 import migrate\nassert migrate(app)==2\n'
  run(migration,ROOT);run(base.VERIFY,ROOT);base.unchanged(before,base.snapshot(root))
  first=base.snapshot(root);run(migration,ROOT);base.unchanged(first,base.snapshot(root))
  rollback=base.COMMON+'\nfrom ops.prepare_rollback_247 import prepare\nassert prepare(app)[0]==2\n'
  run(rollback,ROOT);run(base.VERIFY,a.baseline_dir);run(migration,ROOT);run(base.VERIFY,ROOT)
  assert keys=={f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in (root/'.telegram-journal-keys').glob('*.key')}
 a.output.parent.mkdir(parents=True,exist_ok=True)
 a.output.write_text(json.dumps({'result':'PASS','baseline':BASE,'profiles':2,'migration':'PASS','repeat':'PASS',
     'original_keys_tasks_ids_archive_inbox_voice_quota':'PASS','old_code_read':'PASS','reupgrade':'PASS','production':'NOT_TOUCHED'},indent=2)+'\n')

if __name__=='__main__':main()
