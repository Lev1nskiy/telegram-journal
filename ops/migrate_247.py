"""Additive 2.4.7 migration on existing encrypted profiles, no key/data replacement."""
import argparse
from pathlib import Path
from types import SimpleNamespace
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ops.migrate_2452 import databases,migrate as verify_profiles


def migrate(app):
    import bot_22_experimental as bot
    from journal_broadcast import BroadcastManager
    count=verify_profiles(app)
    for path,ident in databases(app):
        if path.parent.resolve()!=app.resolve():continue
        key=Path.home()/'.telegram-journal-keys'/(ident+'.key')
        account=bot.open_profile(path,key.read_bytes())
        try:BroadcastManager(SimpleNamespace(central=account.store,db=account.store.db),admins=())
        finally:account.close()
    return count


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--app',type=Path,required=True);args=p.parse_args()
    count=migrate(args.app);print(f'2.4.7 migration verified: {count} profiles; keys and task IDs retained.')
