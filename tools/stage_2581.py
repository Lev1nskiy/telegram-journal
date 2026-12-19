"""Запуск от владельца комплекта. По умолчанию выполняется только preflight."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

# В режиме установки привилегированный процесс принимает только архив из stdin.
# Он проверяет его до распаковки, без чтения скриптов из домашнего каталога.
STAGE = r"""
import hashlib,io,os,stat,sys,tempfile,zipfile
from pathlib import Path
digest,commit=sys.argv[1:]
data=sys.stdin.buffer.read(128*1024*1024)
if hashlib.sha256(data).hexdigest()!=digest:raise SystemExit('SOURCE_HASH')
root=Path('/opt/telegram-journal-releases')
for path in (*root.parents,root):
    st=path.lstat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid or st.st_mode&0o022:raise SystemExit('STAGE_PARENT')
os.umask(0o022)
stage=root/'2.5.8.1'
with tempfile.TemporaryDirectory(dir=root) as folder:
    tmp=Path(folder)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        if archive.comment!=commit.encode():raise SystemExit('COMMIT')
        for member in archive.infolist():
            name=member.filename
            if name.startswith('/') or '..' in name.split('/') or '\\' in name or member.is_dir():
                raise SystemExit('PATH')
            target=tmp/name
            target.parent.mkdir(parents=True,exist_ok=True)
            with target.open('xb') as f:f.write(archive.read(member))
            target.chmod(0o755 if (member.external_attr>>16)&0o111 else 0o644)
    tmp.chmod(0o755)
    if stage.exists() or stage.is_symlink():
        if stage.is_symlink() or not stage.is_dir():raise SystemExit('UNSAFE_STAGE')
        for file in tmp.rglob('*'):
            twin=stage/file.relative_to(tmp)
            if twin.is_symlink() or (file.is_file() and (not twin.is_file() or file.read_bytes()!=twin.read_bytes())):
                raise SystemExit('STAGE_MISMATCH')
        if any(not (tmp/f.relative_to(stage)).exists() for f in stage.rglob('*')):raise SystemExit('EXTRA_FILES')
    else:
        tmp.rename(stage)
os.chdir('/')
os.execve('/bin/bash',['bash',str(stage/'ops/install_2581.sh'),'install'],
          {'PATH':'/usr/sbin:/usr/bin:/sbin:/bin','JOURNAL_RELEASE_COMMIT':commit,'SYSTEMD_PAGER':'cat','HOME':'/root'})
"""


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--install",action="store_true")
    parser.add_argument("--manifest",required=True)
    args=parser.parse_args()
    kit=Path(__file__).resolve().parent
    if hashlib.sha256((kit/"SHA256SUMS").read_bytes()).hexdigest()!=args.manifest:
        raise SystemExit("KIT_HASH")
    subprocess.run(["/usr/bin/sha256sum","--strict","--quiet","-c","SHA256SUMS"],check=True,cwd=kit)
    subprocess.run([sys.executable,"-IB",str(kit/"verify_kit.py")],check=True,cwd=kit,stdout=subprocess.DEVNULL)
    evidence=json.loads((kit/"evidence.json").read_bytes())
    subprocess.run(["/usr/bin/systemctl","is-active","--quiet","telegram-journal.service"],check=True)
    if not args.install:
        print("PREFLIGHT_OK",evidence["commit"])
        return
    subprocess.run(["/usr/bin/sudo","-v"],check=True)
    subprocess.run(["/usr/bin/sudo","-n","/usr/bin/python3","-IB","-c",STAGE,
                    evidence["source_sha256"],evidence["commit"]],input=(kit/"source.zip").read_bytes(),check=True)


if __name__=="__main__":
    main()
