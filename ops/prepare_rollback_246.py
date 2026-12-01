"""Expire new UI callbacks/queued cards before restoring 2.4.5.1 or 2.4.5.2 code."""
import argparse
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ops.migrate_2452 import databases,migrate


def prepare(app):
    import bot_22_experimental as bot
    count=migrate(app);removed=0
    for path,ident in databases(app):
        key=Path.home()/'.telegram-journal-keys'/(ident+'.key');account=bot.open_profile(path,key.read_bytes())
        try:
            store=account.store
            with store.db:
                for job,blob in store.db.execute('SELECT id,job FROM queue').fetchall():
                    if '_journal_ui' in store.unpack(blob)[1]:
                        store.db.execute('DELETE FROM queue WHERE id=?',(job,));removed+=1
                store.db.execute('DELETE FROM state WHERE k IN (SELECT key FROM ju_sessions)')
                store.forget('ui_input',store.get('owner'))
                store.forget('ja_search',store.get('owner'))
        finally:account.close()
    return count,removed

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--app',type=Path,required=True);a=p.parse_args()
    try:count,removed=prepare(a.app)
    except Exception:print('UI rollback preparation failed; leave service stopped.',file=sys.stderr);raise SystemExit(1)
    print(f'Rollback prepared: {count} profiles; {removed} transient UI jobs removed; tasks/keys retained.')
