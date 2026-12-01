"""Idempotent 2.4.5 profile open/integrity checks; no archive replay or external API."""
import argparse
import hashlib
from pathlib import Path
import sqlite3
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def databases(app):
    primary=sorted(app.glob('journal-*.sqlite3'))
    result=[]
    for path in primary:
        ident=path.stem.removeprefix('journal-')
        if not ident.isdigit() or path.is_symlink():raise ValueError('Invalid primary path')
        result.append((path,ident))
        folder=app/('accounts-'+ident)
        if folder.is_symlink():raise ValueError('Invalid account path')
        for peer in sorted(folder.glob('journal-*.sqlite3')):
            suffix=peer.stem.removeprefix('journal-')
            if peer.is_symlink() or not suffix.startswith(ident+'-') or not suffix.removeprefix(ident+'-').isdigit():
                raise ValueError('Invalid account path')
            result.append((peer,suffix))
    if not result:raise ValueError('No profiles found')
    return result


def migrate(app):
    import bot_22_experimental as bot
    count=0
    for path,ident in databases(app):
        key_path=Path.home()/'.telegram-journal-keys'/(ident+'.key')
        if not key_path.is_file() or key_path.is_symlink():raise ValueError('Original key required')
        before=hashlib.sha256(key_path.read_bytes()).digest()
        account=bot.open_profile(path,key_path.read_bytes())
        try:
            db=account.store.db
            with db:
                owner=account.store.get('owner')
                if account.store.get('voice_processing_epoch_2451',owner) is None:
                    import time
                    account.store.put(int(time.time()),'voice_processing_epoch_2451',owner)
            if type(account.store.get('owner')) is not int:raise ValueError('Owner missing')
            if db.execute('PRAGMA integrity_check').fetchone()!=('ok',):raise ValueError('Integrity failed')
            if db.execute('PRAGMA foreign_key_check').fetchone():raise ValueError('Foreign key failure')
        finally:account.close()
        if before!=hashlib.sha256(key_path.read_bytes()).digest():raise ValueError('Key changed')
        count+=1
    control=app/'voice-control.sqlite3'
    if control.exists():
        if control.is_symlink():raise ValueError('Invalid quota path')
        with sqlite3.connect(control.resolve().as_uri()+'?mode=ro',uri=True) as db:
            if db.execute('PRAGMA integrity_check').fetchone()!=('ok',):raise ValueError('Quota integrity failed')
    return count


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--app',type=Path,required=True);a=p.parse_args()
    try:count=migrate(a.app)
    except Exception:
        print('Profile migration failed; original keys are required.',file=sys.stderr);raise SystemExit(1)
    print(f'Profile migration verified: {count}; no archive replay or key rotation.')
