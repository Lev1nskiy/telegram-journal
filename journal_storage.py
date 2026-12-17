"""Admission budget for new media; never evicts retained user data to free space."""
from pathlib import Path
import math
import shutil
import threading
import time


class MediaBudget:
    def __init__(self,root,bot_id,quota=12*1024**3,reserve=256*1024**2):
        self.root=Path(root);self.bot_id=bot_id;self.quota=quota;self.reserve=reserve
        self.lock=threading.Lock();self.reserved=0;self.last=0.;self.used=0

    def usage(self):
        paths=list(self.root.glob('*.sqlite3*'))
        folder=self.root/f'accounts-{self.bot_id}'
        if folder.is_dir() and not folder.is_symlink():paths+=list(folder.glob('*.sqlite3*'))
        total=0
        for path in paths:
            if path.is_file() and not path.is_symlink():
                try:total+=path.stat().st_size
                except FileNotFoundError:pass
        return total

    def claim(self,raw_bytes):
        if (isinstance(raw_bytes,bool) or not isinstance(raw_bytes,(int,float))
                or not math.isfinite(raw_bytes) or raw_bytes<=0):
            return 0,0
        with self.lock:
            if time.monotonic()-self.last>1:
                self.used=self.usage();self.last=time.monotonic()
            available=min(self.quota-self.used,shutil.disk_usage(self.root).free-self.reserve)-self.reserved
            # Fernet/base64 plus SQLite/WAL growth require room beyond raw bytes.
            budget=min(raw_bytes,max(0,(available-8192)*3//8))
            charge=budget*8//3+8192 if budget else 0
            self.reserved+=charge
            return budget,charge

    def release(self,charge):
        with self.lock:
            self.reserved=max(0,self.reserved-charge);self.last=0.
