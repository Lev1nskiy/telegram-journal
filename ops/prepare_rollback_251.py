"""Fail-closed откат: никакого автоматического повтора неопределённой доставки."""
import argparse
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ops.migrate_2452 import databases


def prepare(app,previous_version):
    if previous_version!='2.5.0.3 RC':raise ValueError('Unsupported rollback baseline')
    # Служба должна быть остановлена установщиком до вызова. Только чтение до полного preflight.
    for path,_ in databases(Path(app)):
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as db:
            tables={v[0] for v in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if 'jr_control' in tables and db.execute("SELECT 1 FROM jr_control WHERE state IN ('SENDING','UNKNOWN','PENDING') LIMIT 1").fetchone():raise ValueError('ROLLBACK_BLOCKED_CONTROL_DELIVERY')
            if 'jr_sends' in tables and db.execute("SELECT 1 FROM jr_sends WHERE state IN ('SENDING','UNKNOWN') LIMIT 1").fetchone():
                raise ValueError('ROLLBACK_BLOCKED_UNKNOWN_DELIVERY: сохранить новый код и проверить доставку вручную')
            if {'jr_admin_effects','jr_inbox'} <= tables and db.execute('SELECT 1 FROM jr_admin_effects a JOIN jr_inbox i ON a.id=i.id LIMIT 1').fetchone():
                raise ValueError('ROLLBACK_BLOCKED_PARTIAL_ADMIN: старый код не гарантирует дедупликацию')
    # После полного read-only preflight отменяем лишь новые UI/сводки.
    # Старый baseline не знает их внутренних маркеров; архив/задачи/ключи сохраняются.
    import bot_22_experimental as bot
    for path,ident in databases(Path(app)):
        key=Path.home()/'.telegram-journal-keys'/(ident+'.key')
        if key.is_symlink() or not key.is_file():raise ValueError('ORIGINAL_KEY_REQUIRED')
        account=bot.open_profile(path,key.read_bytes())
        try:
            with account.store.db:
                for job,blob in account.store.db.execute('SELECT id,job FROM queue').fetchall():
                    _,payload=account.store.unpack(blob)
                    if '_morning_briefing' in payload or '_deep_search' in payload:
                        account.store.db.execute("UPDATE jmb_daily SET state='CANCELLED_ROLLBACK' WHERE job=?",(job,))
                        account.store.db.execute('DELETE FROM queue WHERE id=?',(job,))
                if account.store.db.execute("SELECT 1 FROM sqlite_master WHERE name='ji_jobs'").fetchone():account.store.db.execute('DELETE FROM ji_jobs')
        finally:account.close()
    return ('2.5.0.3: архив, задачи, исходные очереди и ключи сохранены; новые UI jobs отменены',)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--app',type=Path,required=True);p.add_argument('--previous-version',required=True)
    a=p.parse_args();print(prepare(a.app,a.previous_version))
