"""Cancel new campaigns without replay or database restoration before code rollback."""
import argparse
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ops.migrate_2452 import databases
from ops.prepare_rollback_246 import prepare as expire_ui


def prepare(app):
    import bot_22_experimental as bot
    result=expire_ui(app)
    for path,ident in databases(app):
        if path.parent.resolve()!=app.resolve():continue
        account=bot.open_profile(path,(Path.home()/'.telegram-journal-keys'/(ident+'.key')).read_bytes())
        try:
            db=account.store.db
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='jb_campaigns'").fetchone():continue
            with db:
                db.execute("UPDATE jb_campaigns SET state='CANCELLED',revision=revision+1 WHERE state NOT IN ('COMPLETED','PARTIAL','FAILED','CANCELLED')")
                db.execute("UPDATE jb_deliveries SET status='UNKNOWN_DELIVERY' WHERE status='SENDING'")
                db.execute("UPDATE jb_deliveries SET status='SKIPPED' WHERE status IN ('PENDING','RETRY')")
        finally:account.close()
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--app',type=Path,required=True);args=p.parse_args()
    print('2.4.7 rollback prepared:',prepare(args.app))
