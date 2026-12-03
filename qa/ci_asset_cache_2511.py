"""Content-addressed public model cache; каждый cache hit проверяется по SHA256."""
import fcntl,hashlib,os,re,shutil,tempfile,urllib.request
from pathlib import Path
def materialize(url,target,checksum,size=None):
    root=Path(os.environ['JOURNAL_CI_MODEL_CACHE']).absolute();root.mkdir(mode=0o700,parents=True,exist_ok=True)
    if root.is_symlink() or root.stat().st_uid!=os.getuid() or not re.fullmatch('[0-9a-f]{64}',checksum or ''):raise ValueError('MODEL_CACHE_TRUST')
    asset=root/checksum
    def valid(path):
        if path.is_symlink() or not path.is_file() or size is not None and path.stat().st_size!=size:return False
        h=hashlib.sha256()
        with path.open('rb') as stream:
            for block in iter(lambda:stream.read(1024**2),b''):h.update(block)
        return h.hexdigest()==checksum
    with (root/(checksum+'.lock')).open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if not valid(asset):
            maximum=size if size is not None else 2500*1024**2
            used=sum(p.stat().st_size for p in root.iterdir() if p.is_file() and not p.is_symlink())
            if used+maximum>16*1024**3 or shutil.disk_usage(root).free<maximum+2*1024**3:raise ValueError('MODEL_CACHE_BUDGET')
            fd,name=tempfile.mkstemp(prefix='.download-',dir=root)
            try:
                with os.fdopen(fd,'wb') as stream,urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'journal-ci-model-cache'}),timeout=120) as response:
                    count=0
                    for block in iter(lambda:response.read(1024**2),b''):
                        count+=len(block)
                        if count>maximum:raise ValueError('MODEL_ASSET_SIZE')
                        stream.write(block)
                if not valid(Path(name)):raise ValueError('MODEL_ASSET_CHECKSUM')
                os.chmod(name,0o444);os.replace(name,asset)
            finally:Path(name).unlink(missing_ok=True)
        target=Path(target);target.parent.mkdir(parents=True,exist_ok=True)
        if target.is_symlink():raise ValueError('MODEL_TARGET_SYMLINK')
        if valid(target):return checksum
        if target.exists():
            if target.stat().st_uid!=os.getuid():raise ValueError('MODEL_TARGET_OWNER')
            target.unlink()
        shutil.copyfile(asset,target);target.chmod(0o444)
    return checksum
