"""Добавочная схема поиска; индекс строится позже, без блокировки запуска."""
import argparse
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ops.migrate_2452 import migrate as verify_profiles


def migrate(app):
    # open_profile создаёт только схему и cursor; не загружает ONNX и не обходит архив.
    return verify_profiles(Path(app))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--app',type=Path,required=True)
    args=parser.parse_args();print('2.5.0.2 migration:',migrate(args.app),'profiles; background indexing pending')
