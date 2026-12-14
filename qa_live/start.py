"""Запуск QA из распакованного комплекта без изменения политик PowerShell."""
import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys
import venv

root=Path(__file__).resolve().parent
os.chdir(root)
if sys.version_info[:2]!=(3,12):
    sys.exit('Требуется Python 3.12')
if sys.argv[1:] not in ([],['--check']):
    sys.exit('Разрешён только параметр --check')
seen=set()
for line in Path('SHA256SUMS').read_text(encoding='ascii').splitlines():
    digest,name=line.split('  ',1)
    if not re.fullmatch(r'[\w.-]+',name,re.ASCII) or name in seen:
        sys.exit('Недопустимый путь')
    path=root/name
    if not path.is_file() or path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest()!=digest:
        sys.exit('Нарушена целостность комплекта')
    seen.add(name)
if not {'start.py','iphone.py','test_iphone.py','qa.lock','source.zip','registry.json'}<=seen:
    sys.exit('Не все файлы учтены')
for k in list(os.environ):
    if k.startswith(('VOICE_','JOURNAL_','GROQ_','BOT_TOKEN','PYTHONPATH','PYTHONHOME')):
        del os.environ[k]
os.environ.update(PYTHONUTF8='1',PYTHONNOUSERSITE='1')
env=root/'.venv'
python=env/('Scripts/python.exe' if os.name=='nt' else 'bin/python')
if not python.is_file():venv.EnvBuilder(with_pip=True).create(env)
subprocess.run([python,'-I','-m','pip','install','--disable-pip-version-check','--no-input','--only-binary=:all:','-q','-r','qa.lock'],check=True)
with open('test-iphone.log','wb') as log:
    status=subprocess.run([python,'-B','-m','unittest','-q','test_iphone'],stdout=log,stderr=log)
if status.returncode:sys.exit('Не пройдена локальная проверка. Подробности в test-iphone.log')
print('Самопроверка завершена. Подключение iPhone ещё не проверено.',flush=True)
if not sys.argv[1:]:
    sys.exit(subprocess.call([python,'-B','iphone.py']))
