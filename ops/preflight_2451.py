"""Stdlib-only release resource check, before service interruption."""
import argparse
from pathlib import Path
import shutil
import sys


def check(app, stage, backup, reserve=256*1024**2):
    required=sum(p.stat().st_size for p in stage.rglob('*') if p.is_file() and not p.is_symlink())
    for folder in (app,stage,backup):
        path=folder
        while not path.exists():path=path.parent
        if shutil.disk_usage(path).free < required*2+reserve:
            raise ValueError('Insufficient free space for release and rollback reserve')
    return required


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('app','stage','backup'):p.add_argument('--'+name,type=Path,required=True)
    a=p.parse_args()
    try:check(a.app,a.stage,a.backup)
    except (OSError,ValueError):
        print('Release resource preflight failed.',file=sys.stderr);raise SystemExit(1)
    print('Release resource preflight passed.')
