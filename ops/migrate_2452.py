"""Verify existing profiles without schema replacement, new permissions or key rotation."""
import argparse,hashlib,sqlite3,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ops.migrate_2451 import databases


def migrate(app):
    import bot_22_experimental as bot
    count=0
    for path,ident in databases(app):
        key=Path.home()/'.telegram-journal-keys'/(ident+'.key')
        if key.is_symlink() or not key.is_file():raise ValueError('Original key required')
        original=key.read_bytes();a=bot.open_profile(path,original)
        try:
            if type(a.store.get('owner')) is not int:raise ValueError('Owner missing')
            if a.store.db.execute('PRAGMA integrity_check').fetchone()!=('ok',):raise ValueError('Integrity')
            if a.store.db.execute('PRAGMA foreign_key_check').fetchone():raise ValueError('Foreign key')
        finally:a.close()
        if key.read_bytes()!=original:raise ValueError('Key changed')
        count+=1
    return count

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--app',type=Path,required=True);a=p.parse_args()
    try:count=migrate(a.app)
    except Exception:print('Migration verification failed; original profiles/keys required.',file=sys.stderr);raise SystemExit(1)
    print(f'2.4.5.2 migration verified: {count} profiles; no archive replay.')
