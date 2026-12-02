"""Fail-closed откат: никакого автоматического повтора неопределённой доставки."""
import argparse
from pathlib import Path
import sqlite3
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ops.migrate_2452 import databases


def prepare(app,previous_version):
    if previous_version not in ('2.4.8 RC','2.5.0 RC','2.5.0.1 RC','2.5.0.2 RC'):raise ValueError('Unsupported rollback baseline')
    # Служба должна быть остановлена установщиком до вызова. Только чтение до полного preflight.
    for path,_ in databases(Path(app)):
        with sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True) as db:
            tables={v[0] for v in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if 'jr_control' in tables and db.execute("SELECT 1 FROM jr_control WHERE state IN ('SENDING','UNKNOWN','PENDING') LIMIT 1").fetchone():raise ValueError('ROLLBACK_BLOCKED_CONTROL_DELIVERY')
            if 'jr_sends' in tables and db.execute("SELECT 1 FROM jr_sends WHERE state IN ('SENDING','UNKNOWN') LIMIT 1").fetchone():
                raise ValueError('ROLLBACK_BLOCKED_UNKNOWN_DELIVERY: сохранить новый код и проверить доставку вручную')
            if {'jr_admin_effects','jr_inbox'} <= tables and db.execute('SELECT 1 FROM jr_admin_effects a JOIN jr_inbox i ON a.id=i.id LIMIT 1').fetchone():
                raise ValueError('ROLLBACK_BLOCKED_PARTIAL_ADMIN: старый код не гарантирует дедупликацию')
    if previous_version=='2.4.8 RC':
        from ops.prepare_rollback_250 import prepare as previous
        return previous(app)
    return ('2.5.0 retained search schema; original queues and keys preserved',)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--app',type=Path,required=True);p.add_argument('--previous-version',required=True)
    a=p.parse_args();print(prepare(a.app,a.previous_version))
