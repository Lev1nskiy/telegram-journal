"""Подлинная 2.4.7 → миграция V2 → старый код → повторное обновление, без API."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from qa import verify_upgrade_2452 as fixtures

BASELINE = "c4a34628a839649c887a87fa1be4ea1797fe0125"
EXTRA_SEED = r'''
from types import SimpleNamespace
from journal_broadcast import BroadcastManager
for owner,ident,path in ((11,'99',app/'journal-99.sqlite3'),(33,'99-33',app/'accounts-99/journal-99-33.sqlite3')):
 a=b.open_profile(path,b.key_for(ident,path));s=a.store
 with s.db:
  s.archive.access.remember({'id':'conn-'+str(owner),'user':{'id':owner},'user_chat_id':owner,'is_enabled':True},time.time())
  s.forget('broadcast_started',owner)
  s.put({'updates':owner==11,'news':True,'service':True},'broadcast_preferences',owner)
 if owner==11:
  s.db.execute('CREATE TABLE IF NOT EXISTS journal_accounts(user_id INTEGER PRIMARY KEY,next_tick INTEGER NOT NULL)')
  with s.db:s.db.executemany('INSERT OR IGNORE INTO journal_accounts VALUES (?,0)',((11,),(33,)))
  m=BroadcastManager(SimpleNamespace(central=s,db=s.db),admins={11})
  old=m.create(11,'updates');m.content(11,old['id'],{'text':'Синтетическая прежняя рассылка'})
  old=m.get(11,old['id']);old.update(state='COMPLETED',finished=time.time());m.save(old)
  with s.db:s.db.execute("INSERT INTO jb_deliveries(campaign,recipient,status) VALUES (?,33,'API_ACCEPTED')",(old['id'],))
 a.close()
'''

VERIFY_AUDIENCE = fixtures.COMMON + r'''
from journal_broadcast import BroadcastManager,configured_admins
from types import SimpleNamespace
assert configured_admins('11,33')==frozenset((11,33))
a=b.open_profile(app/'journal-99.sqlite3',b.key_for('99',app/'journal-99.sqlite3'));s=a.store
assert s.db.execute('SELECT count(*) FROM jb_audience').fetchone()[0]==2
facts={owner:s.unpack(blob) for owner,blob in s.db.execute('SELECT recipient,data FROM jb_audience')}
assert facts[11]['eligible'] and facts[33]['reason']=='NOTIFICATION_DISABLED'
assert s.db.execute("SELECT count(*) FROM jb_deliveries WHERE status='API_ACCEPTED'").fetchone()[0]==1
assert s.get('broadcast_started',11) is None
a.close()
'''


def unchanged(before, after):
    # ADD COLUMN расширяет строки старого delivery-протокола; прежние пять
    # полей и история должны сохраниться буквально, новые поля допускают NULL.
    comparable = {name: dict(tables) for name, tables in after.items()}
    for name, tables in before.items():
        if tables.get("jb_deliveries"):
            width = len(tables["jb_deliveries"][0])
            comparable[name]["jb_deliveries"] = [row[:width] for row in after[name]["jb_deliveries"]]
    fixtures.unchanged(before, comparable)


def snapshot(root):
    # sqlite Connection.__exit__ завершает транзакцию, но не закрывает дескриптор.
    import sqlite3
    from contextlib import closing
    result = {}
    for path in sorted((root / "app").rglob("*.sqlite3")):
        with closing(sqlite3.connect(path)) as db:
            tables = [row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
            result[str(path.relative_to(root))] = {name: db.execute('SELECT * FROM "' + name + '" ORDER BY 1').fetchall() for name in tables}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    assert subprocess.check_output(["git", "-C", str(args.baseline_dir), "rev-parse", "HEAD"], text=True).strip() == BASELINE
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        def run(code, source):
            result = subprocess.run([sys.executable, "-c", code, str(source), str(root)], capture_output=True, text=True)
            if result.returncode:
                raise RuntimeError(result.stderr[-5000:])
        seed = fixtures.SEED.replace("'synthetic'", "'conn-'+str(owner)")
        run(seed + EXTRA_SEED, args.baseline_dir)
        before = snapshot(root)
        keys = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (root / ".telegram-journal-keys").glob("*.key")}
        migration = fixtures.COMMON + "\nfrom ops.migrate_248 import migrate\nassert migrate(app)==2\n"
        run(migration, ROOT)
        run(fixtures.VERIFY, ROOT)
        run(VERIFY_AUDIENCE, ROOT)
        unchanged(before, snapshot(root))
        first = snapshot(root)
        run(migration, ROOT)
        assert first == snapshot(root), "Повторная миграция изменила данные"
        rollback = fixtures.COMMON + "\nfrom ops.prepare_rollback_248 import prepare\nassert prepare(app)[0]==2\n"
        run(rollback, ROOT)
        run(fixtures.VERIFY, args.baseline_dir)
        unchanged(before, snapshot(root))
        run(migration, ROOT)
        run(fixtures.VERIFY, ROOT)
        run(VERIFY_AUDIENCE, ROOT)
        unchanged(before, snapshot(root))
        assert keys == {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (root / ".telegram-journal-keys").glob("*.key")}
    report = {"format": 1, "result": "PASS", "baseline": BASELINE, "profiles": 2,
              "legacy_without_new_start": "PASS", "notification_preferences": "PASS", "existing_campaign_history": "PASS",
              "migration": "PASS", "repeat_migration": "PASS", "old_code_read": "PASS", "reupgrade": "PASS",
              "original_keys_tasks_ids_archive_inbox_voice_quota": "PASS", "telegram_requests": 0, "production": "NOT_TOUCHED"}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(report))


if __name__ == "__main__":
    main()
