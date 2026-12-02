"""Сохранить новые данные и ledger объявления, отменить несовместимые работы V2."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ops.migrate_2452 import databases


def prepare(app):
    import bot_22_experimental as bot
    profiles = cancelled = 0
    for path, ident in databases(app):
        profiles += 1
        if path.parent.resolve() != Path(app).resolve():
            continue
        key = (Path.home() / ".telegram-journal-keys" / (ident + ".key")).read_bytes()
        account = bot.open_profile(path, key)
        try:
            store = account.store
            if store.db.execute("SELECT 1 FROM sqlite_master WHERE name='jb_auto_reports'").fetchone():
                with store.db:
                    cancelled += store.db.execute("UPDATE jb_campaigns SET state='CANCELLED',revision=revision+1 WHERE state NOT IN ('COMPLETED','PARTIAL','FAILED','CANCELLED','COMPLETED_WITH_ZERO_RECIPIENTS')").rowcount
                    store.db.execute("UPDATE jb_deliveries SET status='UNKNOWN_DELIVERY' WHERE status='SENDING'")
                    store.db.execute("UPDATE jb_deliveries SET status='SKIPPED' WHERE status IN ('PENDING','RETRY')")
                    store.db.execute("UPDATE jb_auto_reports SET state='CANCELLED' WHERE state='PENDING'")
                    for owner in [r[0] for r in store.db.execute("SELECT user_id FROM journal_accounts")]:
                        store.forget("jb_admin_input", owner)
                        store.forget("broadcast_input", owner)
            # jb_release_announcements и event ledger остаются: reupgrade не
            # должен создать повторное объявление уже отменённого релиза.
        finally:
            account.close()
    return profiles, cancelled


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", type=Path, required=True)
    args = parser.parse_args()
    print("2.4.8 rollback prepared:", prepare(args.app))
