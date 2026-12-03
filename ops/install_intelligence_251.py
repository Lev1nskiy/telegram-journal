"""Отдельная явная установка LLM. При неподтверждённом выборе отказ до изменений.

Не вызывается основным установщиком; не перезапускает основной Journal.
"""
import argparse,hashlib,json,os,platform,re,shutil,stat,subprocess,tarfile,tempfile,urllib.request
from pathlib import Path

ROOT=Path('/opt/journal-intelligence-2.5.1')
UNIT=Path('/etc/systemd/system/telegram-journal-llm.service')


def trusted(path):
    for p in (*reversed(path.absolute().parents),path.absolute()):
        info=p.lstat()
        if not stat.S_ISDIR(info.st_mode) and p!=path:raise ValueError('UNSAFE_PARENT')
        if stat.S_ISLNK(info.st_mode) or info.st_uid!=0 or info.st_mode&0o022:raise ValueError('ROOT_OWNED_PATH_REQUIRED')


def digest(path):
    value=hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b''):value.update(chunk)
    return value.hexdigest()


def download(url,target,record):
    if not re.fullmatch(r'[0-9a-f]{64}',record['sha256']) or type(record['size']) is not int:raise ValueError('INVALID_PIN')
    fd,name=tempfile.mkstemp(prefix='.download-',dir=target.parent)
    try:
        with os.fdopen(fd,'wb') as stream,urllib.request.urlopen(url,timeout=60) as response:
            size=0
            while chunk:=response.read(1024*1024):
                size+=len(chunk)
                if size>record['size']:raise ValueError('ASSET_SIZE_INVALID')
                stream.write(chunk)
            stream.flush();os.fsync(stream.fileno())
        temporary=Path(name)
        if size!=record['size'] or digest(temporary)!=record['sha256']:raise ValueError('ASSET_CHECKSUM_INVALID')
        temporary.chmod(0o644);temporary.replace(target)
    finally:Path(name).unlink(missing_ok=True)


def selection(registry):
    spec=next((v for v in registry['models'] if v['id']==registry.get('selected')),None)
    if not spec or spec.get('status')!='SHADOW_VALIDATED':raise ValueError('MODEL_SELECTION_NOT_VERIFIED')
    gate=registry.get('installation_gate',{})
    if not all(gate.get(v)=='PASS' for v in ('model_benchmark','license','resource_model','security')):raise ValueError('INSTALLATION_GATES_NOT_VERIFIED')
    if spec['license'] not in ('apache-2.0','mit'):raise ValueError('LICENSE_REVIEW_REQUIRED')
    if not re.fullmatch(r'[0-9a-f]{40}',spec['revision']) or not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+',spec['repository']):raise ValueError('MODEL_REVISION_INVALID')
    if Path(spec['filename']).name!=spec['filename'] or not spec['filename'].endswith('.gguf'):raise ValueError('ASSET_PATH_INVALID')
    return spec,next(v for v in registry['backends'] if v['platform']=='ubuntu-x64')


def install(registry_path):
    import grp,pwd
    if os.geteuid()!=0:raise ValueError('ROOT_REQUIRED')
    trusted(registry_path);trusted(Path(__file__).resolve())
    registry=json.loads(registry_path.read_text());spec,backend=selection(registry)
    if platform.machine()!='x86_64' or 'avx2' not in Path('/proc/cpuinfo').read_text():raise ValueError('CPU_BACKEND_NOT_VERIFIED')
    meminfo=dict(re.findall(r'^(MemTotal|MemAvailable):\s+(\d+)',Path('/proc/meminfo').read_text(),re.M))
    if int(meminfo['MemTotal'])<3800*1024 or int(meminfo['MemAvailable'])<2304*1024:raise ValueError('RESERVED_MEMORY_UNAVAILABLE')
    trusted(ROOT.parent)
    if ROOT.exists():raise ValueError('EXISTING_LLM_INSTALL_REQUIRES_REVIEW')
    if shutil.disk_usage(ROOT.parent).free<spec['size']+backend['size']*4+1024**3:raise ValueError('INSUFFICIENT_DISK')
    ROOT.mkdir(mode=0o755)
    # Никаких вызовов systemctl основного приложения даже при ошибке этого шага.
    try:
        download(f"https://huggingface.co/{spec['repository']}/resolve/{spec['revision']}/{spec['filename']}?download=true",ROOT/'model.gguf',spec)
        expected='https://github.com/ggml-org/llama.cpp/releases/download/'+registry['backend_revision']+'/'
        if not backend['url'].startswith(expected) or Path(backend['filename']).name!=backend['filename']:raise ValueError('BACKEND_SOURCE_INVALID')
        archive=ROOT/'backend.tar.gz';download(backend['url'],archive,backend)
        unpack=ROOT/'unpack';unpack.mkdir(mode=0o755)
        with tarfile.open(archive) as stream:stream.extractall(unpack,filter='data')
        server=next(unpack.rglob('llama-server'));target=ROOT/'backend';shutil.copytree(server.parent,target)
        for path in target.rglob('*'):
            if path.is_symlink():
                if not path.resolve().is_relative_to(target.resolve()):raise ValueError('BACKEND_SYMLINK_ESCAPE')
            else:path.chmod(0o755 if path.is_dir() or path.name=='llama-server' else 0o644)
        for path in (ROOT/'model.gguf',target/'llama-server'):trusted(path)
        (ROOT/'intelligence_models.json').write_bytes(registry_path.read_bytes());(ROOT/'intelligence_models.json').chmod(0o644)
        try:grp.getgrnam('journal-llm-client')
        except KeyError:subprocess.run(['groupadd','--system','journal-llm-client'],check=True)
        try:pwd.getpwnam('journal-llm')
        except KeyError:subprocess.run(['useradd','--system','--no-create-home','--home-dir','/nonexistent','--shell','/usr/sbin/nologin','--gid','journal-llm-client','journal-llm'],check=True)
        subprocess.run(['usermod','-a','-G','journal-llm-client','journal'],check=True)
        template=Path(__file__).with_name('telegram-journal-llm.service');trusted(template);trusted(UNIT.parent)
        if UNIT.exists():raise ValueError('EXISTING_LLM_UNIT_REQUIRES_REVIEW')
        shutil.copyfile(template,UNIT);UNIT.chmod(0o644)
        subprocess.run(['systemctl','daemon-reload'],check=True)
        print('Установлено. Служба не запущена. Проверка Unix socket и inference обязательна до SHADOW; основной Journal не перезапущен.')
    except Exception:
        print('LLM не установлен полностью. Основной Journal не изменён; сохранены файлы для диагностики.')
        raise


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--registry',type=Path,required=True);a=p.parse_args();install(a.registry)
