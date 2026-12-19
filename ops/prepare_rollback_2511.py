"""Read-only guard отката в совместимый baseline; UNKNOWN не отправляется повторно."""
import argparse,sqlite3,sys
from pathlib import Path
from contextlib import closing
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ops.migrate_2452 import databases

def prepare(app,previous_version):
    if previous_version not in ('2.5.1 RC','2.5.1.1 RC','2.5.2 RC','2.5.3 RC','2.5.4 RC','2.5.5 RC','2.5.5.2 RC','2.5.6 RC','2.5.6.1 RC','2.5.6.2 RC','2.5.7 RC','2.5.7.1 RC','2.5.8 RC'):raise ValueError('Unsupported rollback baseline')
    for path,_ in databases(Path(app)):
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as db:
            tables={v[0] for v in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            for table in ('jr_sends','jr_control'):
                if table in tables and db.execute(f"SELECT 1 FROM {table} WHERE state IN ('SENDING','UNKNOWN') LIMIT 1").fetchone():raise ValueError('ROLLBACK_BLOCKED_UNKNOWN_DELIVERY')
    return (f'{previous_version}: архив, задачи, сводки, очереди и ключи сохраняются; производный индекс пересоздаётся старым кодом',)
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--app',type=Path,required=True);p.add_argument('--previous-version',required=True);a=p.parse_args();print(prepare(a.app,a.previous_version))
