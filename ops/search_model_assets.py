"""Явная установка закреплённых весов root-оператором, вне runtime бота."""
import argparse
import json
import os
from pathlib import Path
import shutil
import stat
import sys
import tempfile
import urllib.request

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from search_model import file_sha256,OnnxEncoder,validate_registry


def trusted(path):
    for entry in (*reversed(path.parents),path):
        info=entry.lstat()
        if stat.S_ISLNK(info.st_mode) or info.st_uid!=0 or info.st_mode & 0o022:
            raise ValueError('MODEL_PATH_UNTRUSTED')


def install(registry,root):
    if os.geteuid()!=0:raise ValueError('MODEL_INSTALL_REQUIRES_ROOT')
    validate_registry(registry)
    spec=registry['models'][registry['selected']]
    root=root.absolute()
    trusted(root.parent)
    root.mkdir(mode=0o755,exist_ok=True)
    if root.is_symlink():raise ValueError('MODEL_PATH_UNTRUSTED')
    trusted(root)
    # Установщик задаёт umask 077. Публичные веса должны быть доступны journal
    # для чтения/обхода, при сохранении записи исключительно для root.
    root.chmod(0o755)
    target=root/spec['id']
    if not target.exists():target.mkdir(mode=0o755);target.chmod(0o755)
    trusted(target)
    target.chmod(0o755)
    needed=sum(v['size'] for v in spec['files'].values())
    if shutil.disk_usage(target).free < needed+256*1024**2:raise ValueError('MODEL_LOW_DISK')
    for name,record in spec['files'].items():
        if name not in ('model.onnx','tokenizer.json'):raise ValueError('MODEL_ASSET_NAME')
        path=target/name
        if path.exists():
            trusted(path)
            if path.stat().st_size==record['size'] and file_sha256(path)==record['sha256']:
                path.chmod(0o644)
                continue
        url=record['url']
        prefix='https://huggingface.co/'+spec['repository']+'/resolve/'+spec['revision']+'/'
        if not url.startswith(prefix) or '..' in url[len(prefix):].split('/'):
            raise ValueError('MODEL_ASSET_SOURCE')
        fd,temporary=tempfile.mkstemp(prefix='.model-',dir=target)
        try:
            with os.fdopen(fd,'wb') as stream,urllib.request.urlopen(url,timeout=120) as source:
                count=0
                for block in iter(lambda:source.read(1024*1024),b''):
                    count+=len(block)
                    if count>record['size']:raise ValueError('MODEL_ASSET_SIZE')
                    stream.write(block)
                stream.flush();os.fsync(stream.fileno())
            temporary=Path(temporary)
            if temporary.stat().st_size!=record['size'] or file_sha256(temporary)!=record['sha256']:
                raise ValueError('MODEL_ASSET_CHECKSUM')
            temporary.chmod(0o644);os.replace(temporary,path)
        finally:Path(temporary).unlink(missing_ok=True)
    notice=target/'NOTICE.json'
    if notice.exists():trusted(notice)
    notice.write_bytes((json.dumps({'repository':spec['repository'],'revision':spec['revision'],
        'license':spec['license'],'model_card':'https://huggingface.co/'+spec['repository']+'/blob/'+spec['revision']+'/README.md'},indent=2)+'\n').encode())
    notice.chmod(0o644)
    OnnxEncoder(spec,target,protected=True).verify()
    return {'result':'PASS','model':spec['id'],'revision':spec['revision'],
            'files':{k:v['sha256'] for k,v in spec['files'].items()}}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--registry',type=Path,default=Path(__file__).resolve().parents[1]/'search_models.json')
    parser.add_argument('--root',type=Path,default=Path('/opt/journal-search-models'))
    args=parser.parse_args()
    print(json.dumps(install(json.loads(args.registry.read_text(encoding='utf-8')),args.root)),flush=True)
