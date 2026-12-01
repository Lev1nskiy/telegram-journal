"""Add UI metadata tables on the original encrypted profiles; retain keys and task IDs."""
import argparse
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ops.migrate_2452 import migrate

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--app',type=Path,required=True);a=p.parse_args()
    try:count=migrate(a.app)
    except Exception:print('2.4.6 migration verification failed; original keys required.',file=sys.stderr);raise SystemExit(1)
    print(f'2.4.6 migration verified: {count} original profiles; no archive replay or key rotation.')
