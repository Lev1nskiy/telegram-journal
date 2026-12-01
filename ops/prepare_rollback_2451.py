"""Code-only rollback 2.4.5.1 -> authentic 2.4.5. Run after all workers stop."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ops.migrate_2451 import databases


def prepare(app):
    import bot_22_experimental as bot
    from voice_asr import FreeTierQuotaManager
    count=cancelled=0
    for path,ident in databases(app):
        key_path=Path.home()/'.telegram-journal-keys'/(ident+'.key')
        if not key_path.is_file() or key_path.is_symlink():raise ValueError('Original key required')
        account=bot.open_profile(path,key_path.read_bytes())
        try:
            store=account.store
            # Terminal states and persistent quota reservations are never reset.
            with store.db:
                active=store.db.execute("SELECT id FROM jv_jobs WHERE state IN ('PENDING','PROCESSING','WAITING_FOR_QUOTA','TRANSCRIBED')").fetchall()
                cancelled+=store.db.execute("UPDATE jv_jobs SET state='CANCELLED',lease=0 WHERE state IN ('PENDING','PROCESSING','WAITING_FOR_QUOTA','TRANSCRIBED')").rowcount
            quota=FreeTierQuotaManager(app/'voice-control.sqlite3',store.voice.config)
            try:
                for (job,) in active:quota.release(job)
            finally:quota.close()
        finally:account.close()
        count+=1
    return count,cancelled


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--app',type=Path,required=True);a=p.parse_args()
    try:count,cancelled=prepare(a.app)
    except Exception:
        print('Rollback preparation failed; leave service stopped for inspection.',file=sys.stderr);raise SystemExit(1)
    print(f'Rollback prepared: {count} profiles; {cancelled} active voice jobs cancelled, terminal jobs and quotas retained.')
