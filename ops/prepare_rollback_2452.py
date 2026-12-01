"""2.4.5.2 -> 2.4.5.1: keep tasks, voice jobs and quota; expire transient search sessions."""
import argparse,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ops.migrate_2452 import databases,migrate


def prepare(app):
    import bot_22_experimental as bot
    count=migrate(app)
    for path,ident in databases(app):
        key=Path.home()/'.telegram-journal-keys'/(ident+'.key');a=bot.open_profile(path,key.read_bytes())
        try:
            with a.store.db:a.store.forget('ja_search',a.store.get('owner'))
        finally:a.close()
    return count,0

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--app',type=Path,required=True);a=p.parse_args()
    try:count,_=prepare(a.app)
    except Exception:print('Rollback preparation failed; leave service stopped.',file=sys.stderr);raise SystemExit(1)
    print(f'2.4.5.1 rollback prepared: {count} profiles; tasks/voice jobs/quotas retained.')
