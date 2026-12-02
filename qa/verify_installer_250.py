"""Actual Bash control flow in a rootless user/mount namespace, mocked systemd/pip.

Never runs systemd, modifies host /opt, or contacts Telegram/Groq. Not a real VPS install.
"""
import argparse,hashlib,json,os,shutil,subprocess,sys,tempfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
BASE='495ae861b228b8e67467dfb6037b2fac3e10bc11'
EMULATOR=r'''
import json,os,runpy,shutil,signal,subprocess,sys,time
from pathlib import Path
root=Path('/run/fixture');case=(root/'case').read_text();name=Path(sys.argv[0]).name;args=sys.argv[1:]
real=(root/'python-path').read_text();stage=Path('/opt/telegram-journal-releases/2.5.0');app=Path('/opt/telegram-journal/app')
state=json.loads((root/'state.json').read_text())
def save(): (root/'state.json').write_text(json.dumps(state))
def fail(phase):
 if case==phase:raise SystemExit(1)
def selected():
 runtime=Path('/etc/systemd/system/telegram-journal.service.d/99-journal-runtime.conf')
 description=Path('/etc/systemd/system/telegram-journal.service.d/zz-journal-description.conf')
 return ('/opt/journal-runtime-2.5.0' if runtime.exists() else '/opt/journal-runtime-2.4.5.1',
         'Telegram Journal 2.5.0 RC' if description.exists() else 'Telegram Journal 2.4.5.1 RC')
if name=='stat':
 if args[:2]==['-c','%u']:print(0);raise SystemExit
 os.execv('/run/fixture/real-stat',['stat',*args])
if name=='sleep':raise SystemExit
if name=='age':raise SystemExit
if name=='journalctl':
 if not(case=='banner' and selected()[1].endswith('2.5.0 RC')):print('Журнал '+selected()[1].removeprefix('Telegram Journal ')+'. Бот запущен.')
 raise SystemExit
if name=='systemctl':
 action=args[0]
 if action=='show':
  prop=args[args.index('-p')+1]
  runtime,description=selected()
  values={'WorkingDirectory':str(app),'User':'journal','MainPID':str(state['pid']),
          'Description':description,'ExecStart':'{ path='+runtime+'/bin/python ; argv[]='+runtime+'/bin/python '+str(app/'bot_22_experimental.py')+' ; }'}
  print(values[prop]);raise SystemExit
 if action=='is-active':raise SystemExit(0 if state['pid'] else 3)
 if action=='stop':fail('stop');state['pid']=0;save();raise SystemExit
 if action=='start':
  if selected()[1].endswith('2.5.0 RC'):fail('start')
  state['pid']=2222 if selected()[1].endswith('2.5.0 RC') else 1111;save()
  (app/'.journal-health.json').write_text(json.dumps({'format':1,'at':time.time(),'heartbeat':time.time(),
       'healthy':not(case=='health' and state['pid']==2222),'external_api_stale':False}))
  raise SystemExit
 if action=='daemon-reload':raise SystemExit
 raise SystemExit(2)
if name=='runuser':
 os.environ['HOME']='/run/fixture/home'
 executable=args[args.index('--')+1];remaining=args[args.index('--')+2:]
 os.execvp(executable,[executable,*remaining])
if name in ('python','python3'):
 (root/'entered').write_text('Bash reached isolated interpreter')
 if args[:3]==['-I','-m','venv']:
  target=Path(args[3]);(target/'bin').mkdir(parents=True);shutil.copy2(__file__,target/'bin/python');raise SystemExit
 if args[:3]==['-I','-m','pip']:fail('dependencies');raise SystemExit
 if args[:2]==['-I','-c'] and 'unittest' in args[2]:fail('tests');raise SystemExit
 script=Path(args[1]).name if args and args[0]=='-I' and len(args)>1 else ''
 if script=='search_model_assets.py':fail('model');raise SystemExit
 if script=='check_search_model.py':fail('model_checksum');raise SystemExit
 if script=='preflight_2451.py':fail('space')
 if script=='backup_application.py':
  fail('backup');backup=Path('/var/backups/telegram-journal/application-fixture.tar.gz.age');backup.parent.mkdir(parents=True,exist_ok=True);backup.write_bytes(b'age-encryption.org/v1\nfixture-control-flow-only')
  (root/'backup-created').write_text('simulated control-plane backup');print(backup);raise SystemExit
 if script=='deployment_receipt_250.py':
  fail('receipt');(root/'receipt-created').write_text('simulated receipt control flow only');raise SystemExit
 if script=='migrate_250.py':fail('migration')
 if script in ('controller.py','release_files.py') and len(args)>2 and args[2]=='install' and case in ('copy','interrupt','rollback_descriptor'):
  sys.path.insert(0,str(stage));from ops import release_files as release
  if case=='copy':
   original=release.atomic_copy;counter=[0]
   def broken(source,target):
    original(source,target);counter[0]+=1
    if counter[0]==3:raise OSError('synthetic copy failure')
   release.atomic_copy=broken
  result=release.install(stage,app,Path(args[args.index('--previous')+1]))
  if case=='interrupt':os.kill(os.getppid(),signal.SIGTERM)
  if case=='rollback_descriptor':
   previous=Path(args[args.index('--previous')+1]);(previous/'README.md').write_text('synthetic corrupt undo')
   raise SystemExit(1)
  raise SystemExit
 os.execv(real,[real,*args])
raise SystemExit(2)
'''
SEED=r'''
import sys
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,sys.argv[1]);import bot_22_experimental as b
root=Path(sys.argv[2]);app=root/'app';home=root/'home'
with patch('pathlib.Path.home',return_value=home):
 p=app/'journal-99.sqlite3';a=b.open_profile(p,b.key_for('99',p))
 with a.store.db:a.store.put(11,'owner')
 a.close()
'''


def copy_public(source,target):
 target.mkdir(parents=True)
 # Копируем опубликованный манифест без пересоздания: иначе тест скрывает
 # неверные суммы CRLF/LF. Инъекции checksum/baseline происходят только позже.
 names=[]
 for line in (source/'SHA256SUMS').read_text().splitlines():
  expected,name=line.split('  ',1);p=Path(name)
  if p.is_absolute() or '..' in p.parts or name in names:raise ValueError('Unsafe fixture manifest')
  if hashlib.sha256((source/p).read_bytes()).hexdigest()!=expected:raise ValueError('Published manifest mismatch: '+name)
  names.append(name)
 for name in [*names,'SHA256SUMS']:
  p=source/name;dest=target/name;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,dest);dest.chmod(0o644)
 for p in target.rglob('*'):
  if p.is_dir():p.chmod(0o755)
 target.chmod(0o755)


def run_case(baseline,case):
 with tempfile.TemporaryDirectory(prefix='journal-installer-fixture-') as folder:
  f=Path(folder);(f/'home').mkdir();(f/'case').write_text(case);(f/'state.json').write_text(json.dumps({'pid':1111}))
  (f/'python-path').write_text(sys.executable)
  copy_public(ROOT,f/'stage');copy_public(baseline,f/'app')
  # Preserve the authentic baseline manifest itself, byte for byte.
  shutil.copy2(baseline/'SHA256SUMS',f/'app/SHA256SUMS')
  subprocess.run([sys.executable,'-c',SEED,str(baseline),str(f)],check=True,capture_output=True)
  (f/'app/.bot-token').write_text('SYNTHETIC-NOT-A-TOKEN')
  before={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (f/'home/.telegram-journal-keys').glob('*')}
  fixture_emulator=f/'emulator';fixture_emulator.write_text('#!'+sys.executable+'\n'+EMULATOR);fixture_emulator.chmod(0o755)
  shutil.copy2('/usr/bin/stat',f/'real-stat')
  (f/'bin').mkdir()
  for original in Path('/usr/bin').iterdir():
   (f/'bin'/original.name).symlink_to('/run/host-bin/'+original.name)
  for name in ('python3','systemctl','journalctl','runuser','sleep','stat','age'):
   target=f/'bin'/name
   target.unlink(missing_ok=True);shutil.copy2(fixture_emulator,target)

  if case=='baseline':(f/'app/README.md').write_text('synthetic baseline mismatch')
  if case=='checksum':(f/'stage/README.md').write_text('synthetic checksum mismatch')
  # setup-python размещает Python и зависимости в /opt/hostedtoolcache.
  # Изолированный /opt скрывает их; возвращаем только read-only interpreter,
  # сохраняя изоляцию каталогов приложения, runtime и отката.
  interpreter_mounts=[]
  for prefix in sorted({sys.prefix,sys.base_prefix}):
   if Path('/opt') in Path(prefix).parents:
    interpreter_mounts+=['--ro-bind',prefix,prefix]
  command=['bwrap','--unshare-user','--uid','0','--gid','0','--unshare-pid','--ro-bind','/','/',
           '--proc','/proc','--dev','/dev','--tmpfs','/opt',*interpreter_mounts,
           '--tmpfs','/var','--tmpfs','/etc','--ro-bind','/etc/passwd','/etc/passwd','--ro-bind','/etc/group','/etc/group','--tmpfs','/run','--ro-bind','/usr/bin','/run/host-bin','--bind',str(f/'bin'),'/usr/bin',
           '--bind',str(f),'/run/fixture','--bind',str(f/'stage'),'/opt/telegram-journal-releases/2.5.0',
           '--bind',str(f/'app'),'/opt/telegram-journal/app']
  command+=['--ro-bind',str(fixture_emulator),'/usr/sbin/runuser','--chdir','/run/fixture',
            '/bin/bash','/opt/telegram-journal-releases/2.5.0/ops/install_candidate.sh','age1syntheticfixture','495ae861b228b8e67467dfb6037b2fac3e10bc11']
  if case=='explicit_rollback':
   script='/opt/telegram-journal-releases/2.5.0/ops/install_candidate.sh'
   command=command[:-4]+['/bin/bash','-c','/bin/bash "$1" "$2" "$3" && for code in /var/backups/telegram-journal-code/release-*/code; do /bin/bash "$1" --rollback "$code"; done','fixture',script,'age1syntheticfixture','495ae861b228b8e67467dfb6037b2fac3e10bc11']
  result=subprocess.run(command,capture_output=True,text=True,timeout=90)
  state=json.loads((f/'state.json').read_text());description=(f/'app/bot_22_experimental.py').read_text()
  current='2.5.0' if 'VERSION = "2.5.0 RC"' in description else BASE_VERSION
  expected_success=case in ('success','explicit_rollback')
  keys_same=before=={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (f/'home/.telegram-journal-keys').glob('*')}
  passed=(result.returncode==0 if expected_success else result.returncode!=0) and keys_same and (f/'entered').exists()
  expected_phase={'baseline':'validate','checksum':'validate','space':'resources','dependencies':'runtime','model':'search-model','model_checksum':'search-model','tests':'tests',
                  'backup':'backup','stop':'stop','copy':'install','migration':'migration','start':'start','banner':'start',
                  'health':'health','interrupt':'install','rollback_descriptor':'install'}
  if not expected_success and case!='receipt':passed &= 'phase='+expected_phase[case] in result.stderr
  if case=='explicit_rollback':passed &= current==BASE_VERSION and state['pid']==1111
  elif case=='rollback_descriptor':passed &= state['pid']==0
  elif expected_success:passed &= current=='2.5.0' and state['pid']==2222
  elif case=='receipt':passed &= current=='2.5.0' and state['pid']==2222 and not (f/'receipt-created').exists()
  else:passed &= current==BASE_VERSION and state['pid']==1111
  return {'case':case,'status':'PASS' if passed else 'FAIL','exit_code':result.returncode,
          'installed_version':current,'simulated_pid':state['pid'],'keys_unchanged':keys_same,
          'diagnostic':result.stderr[-900:] if not passed else ''}


def main():
 p=argparse.ArgumentParser();p.add_argument('--baseline-dir',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
 global BASE_VERSION, EMULATOR
 actual=subprocess.check_output(['git','-C',str(a.baseline_dir),'rev-parse','HEAD'],text=True).strip()
 BASE_VERSION={'495ae861b228b8e67467dfb6037b2fac3e10bc11':'2.4.8'}[actual]
 EMULATOR=EMULATOR.replace('2.4.5.1',BASE_VERSION)
 cases=('success','explicit_rollback','baseline','checksum','space','dependencies','model','model_checksum','tests','backup','stop','copy','migration','start','banner','health','interrupt','rollback_descriptor','receipt')
 report={'format':1,'mode':'rootless namespace; actual Bash and release-file operations; mocked systemd/stat/pip/runuser/backup/receipt; cryptography and real backup verified separately; no real root privilege',
         'baseline':actual,'candidate_manifest_sha256':hashlib.sha256((ROOT/'SHA256SUMS').read_bytes()).hexdigest(),
         'manifest_preserved':True,
         'real_systemd_ubuntu_install':'NOT RUN','cases':[]}
 a.output.parent.mkdir(parents=True,exist_ok=True)
 for case in cases:
  report['cases'].append(run_case(a.baseline_dir,case));a.output.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8',newline='\n')
  print(case,report['cases'][-1]['status'],flush=True)
  if report['cases'][-1]['status']!='PASS':print(report['cases'][-1]['diagnostic'],flush=True)
 if any(r['status']!='PASS' for r in report['cases']):raise SystemExit(1)


if __name__=='__main__':main()
