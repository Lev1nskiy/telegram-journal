"""Добавочная миграция Broadcast V2 без отправок, повторного /start и смены ключей."""
import argparse
from pathlib import Path
from types import SimpleNamespace
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ops.migrate_2452 import databases, migrate as verify_profiles


def migrate(app):
    import bot_22_experimental as bot
    from broadcast_audience import profile_facts, positive_id
    from journal_broadcast import BroadcastManager
    app = Path(app)
    count = verify_profiles(app)
    for path, ident in databases(app):
        if path.parent.resolve() != app.resolve():
            continue
        account = bot.open_profile(path, (Path.home() / ".telegram-journal-keys" / (ident + ".key")).read_bytes())
        try:
            central = account.store
            primary_owner = central.get("owner")
            if not positive_id(primary_owner):
                raise ValueError("Неполный первичный профиль")
            central.db.execute("CREATE TABLE IF NOT EXISTS journal_accounts(user_id INTEGER PRIMARY KEY,next_tick INTEGER NOT NULL)")
            with central.db:
                central.db.execute("INSERT OR IGNORE INTO journal_accounts VALUES (?,0)", (primary_owner,))
            manager = BroadcastManager(SimpleNamespace(central=central, db=central.db, bot=bot, path=path), admins=())
            owners = [r[0] for r in central.db.execute("SELECT user_id FROM journal_accounts ORDER BY user_id LIMIT 10001")]
            if len(owners) > 10000:
                raise ValueError("Больше 10000 профилей: нужна отдельная порционная миграция")
            for owner in owners:
                if owner == primary_owner:
                    manager.audience.remember(owner, profile_facts(account, "updates", owner))
                    continue
                profile_path = app / ("accounts-" + ident) / f"journal-{ident}-{owner}.sqlite3"
                key_path = Path.home() / ".telegram-journal-keys" / f"{ident}-{owner}.key"
                if (not profile_path.is_file() or profile_path.is_symlink()
                        or not key_path.is_file() or key_path.is_symlink()):
                    manager.audience.remember(owner, {"eligible": False, "reason": "PROFILE_INCOMPLETE", "connections": [], "connection_count": 0})
                    continue
                profile = bot.open_profile(profile_path, key_path.read_bytes())
                try:
                    manager.audience.remember(owner, profile_facts(profile, "updates", owner))
                finally:
                    profile.close()
            with central.db:
                central.db.execute("INSERT INTO jb_schema VALUES ('broadcast',2) ON CONFLICT(name) DO UPDATE SET version=2")
        finally:
            account.close()
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", type=Path, required=True)
    args = parser.parse_args()
    print("2.4.8 migration verified:", migrate(args.app), "profiles; no messages sent")
