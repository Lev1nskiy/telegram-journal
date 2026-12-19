"""Устойчивое создание автоматической кампании и итоговых отчётов."""
import secrets
import time

from deployment_events import VerifiedDeployment
from journal_broadcast import attach_post_views
from release_announcements import build_announcement_views, version_key


def initialize(manager):
    manager.db.executescript("""
      CREATE TABLE IF NOT EXISTS jb_deployment_events(id TEXT PRIMARY KEY,release_key TEXT NOT NULL,state TEXT NOT NULL,data BLOB NOT NULL);
      CREATE TABLE IF NOT EXISTS jb_release_announcements(release_key TEXT PRIMARY KEY,campaign TEXT NOT NULL);
      CREATE TABLE IF NOT EXISTS jb_event_files(fingerprint TEXT PRIMARY KEY,state TEXT NOT NULL);
      CREATE TABLE IF NOT EXISTS jb_auto_reports(campaign TEXT PRIMARY KEY,state TEXT NOT NULL,due REAL NOT NULL DEFAULT 0);
    """)


async def ingest(manager, verified):
    from broadcast_admin import settings
    if not isinstance(verified, VerifiedDeployment):
        raise ValueError("Нужно проверенное Deployment Event")
    event = verified.data
    if version_key(event["release_version"]) != version_key(manager.runtime.bot.VERSION):
        raise ValueError("Событие другой запущенной версии")
    key, event_id = verified.release_key, event["deployment_id"]
    row = manager.db.execute("SELECT state,data FROM jb_deployment_events WHERE id=?", (event_id,)).fetchone()
    if row and manager.store.unpack(row[1]) != event:
        raise ValueError("Повторный deployment_id имеет другое содержимое")
    if row and row[0] == "DISABLED":
        return None
    allowed = event["announcement_enabled"] and settings(manager)["automatic_announcements"]
    with manager.db:
        manager.db.execute("INSERT OR IGNORE INTO jb_deployment_events VALUES (?,?,?,?)",
                           (event_id, key, "RECEIVED" if allowed else "DISABLED", manager.store.pack(event)))
    if not allowed:
        return None
    row = manager.db.execute("SELECT campaign FROM jb_release_announcements WHERE release_key=?", (key,)).fetchone()
    if row:
        ident = row[0]
    else:
        if manager.db.execute("SELECT count(*) FROM jb_campaigns").fetchone()[0] >= 10000:
            raise ValueError("Достигнут бюджет истории кампаний")
        ident = secrets.token_hex(6)
        mode = settings(manager)["announcement_mode"]
        short_payload, full_payload = build_announcement_views(
            event["release_notes"], mode, verified=True, release_commit=event["release_commit"]
        )
        initial = "full" if mode == "detailed" and full_payload is not None else "short"
        payload, post_views = attach_post_views(ident, short_payload, full_payload, initial=initial)
        campaign = {"id": ident, "owner": 0, "category": "updates", "state": "PREPARING", "due": 0,
                    "revision": 0, "created": time.time(), "version": event["release_version"],
                    "method": "sendMessage", "payload": payload,
                    "automatic": True, "release_key": key, "deployment_id": event_id,
                    "release_commit": event["release_commit"], "announcement_mode": mode, "prepare_attempts": 0}
        if post_views:
            campaign["post_views"] = post_views
        with manager.db:
            # Создание кампании и уникального release key — одна транзакция.
            manager.db.execute("INSERT INTO jb_owners VALUES (?,0)",(ident,))
            manager.db.execute("INSERT INTO jb_campaigns VALUES (?,?,?,?,?,?)",
                               (ident, "PREPARING", 0, 0, manager.store.pack(campaign), key))
            manager.db.execute("INSERT INTO jb_release_announcements VALUES (?,?)", (key, ident))
    await prepare(manager, ident)
    with manager.db:
        manager.db.execute("UPDATE jb_deployment_events SET state='CAMPAIGN_CREATED' WHERE id=?", (event_id,))
    return ident


async def prepare(manager, ident):
    from broadcast_admin import settings
    row = manager.db.execute("SELECT state,data,due FROM jb_campaigns WHERE id=?", (ident,)).fetchone()
    if not row or row[0] != "PREPARING" or row[2] > time.time():
        return
    campaign = manager.store.unpack(row[1])
    try:
        audience = await manager.audience.snapshot("updates")
        current = manager.db.execute("SELECT state FROM jb_campaigns WHERE id=?", (ident,)).fetchone()
        if not current or current[0] != "PREPARING":
            return
        if not settings(manager)["automatic_announcements"]:
            campaign.update(state="CANCELLED", finished=time.time(), reason="ADMIN_DISABLED", revision=campaign["revision"] + 1)
            manager.save(campaign)
            request_report(manager, ident)
            return
        pending = manager.db.execute("SELECT count(*) FROM jb_deliveries WHERE status IN ('PENDING','RETRY','SENDING')").fetchone()[0]
        total = manager.db.execute("SELECT count(*) FROM jb_deliveries").fetchone()[0]
        if pending + audience["eligible"] > 20000 or total + audience["eligible"] > 200000:
            raise ValueError("Бюджет очереди/истории доставок исчерпан")
        with manager.db:
            manager.db.executemany("INSERT OR IGNORE INTO jb_deliveries(campaign,recipient,status) VALUES (?,?,'PENDING')",
                                  ((ident, owner) for owner in audience["recipients"]))
            campaign.update(state="RUNNING", due=0, revision=campaign["revision"] + 1,
                            recipient_count=audience["eligible"],
                            audience_summary={k: v for k, v in audience.items() if k not in ("recipients", "addresses")})
            manager.save(campaign)
        manager.finish_campaign(ident)
    except Exception:
        # Ошибка чтения/бюджета не считается пустой успешной аудиторией.
        campaign["prepare_attempts"] += 1
        campaign.update(due=time.time() + min(60, 2 ** campaign["prepare_attempts"]))
        if campaign["prepare_attempts"] >= 5:
            campaign.update(state="FAILED", finished=time.time(), reason="AUDIENCE_PREPARATION_FAILED")
        manager.save(campaign)
        if campaign["state"] == "FAILED":
            request_report(manager, ident)


def request_report(manager, ident):
    row = manager.db.execute("SELECT data FROM jb_campaigns WHERE id=?", (ident,)).fetchone()
    if row and manager.store.unpack(row[0]).get("automatic"):
        with manager.db:
            manager.db.execute("INSERT OR IGNORE INTO jb_auto_reports VALUES (?,'PENDING',0)", (ident,))


async def tick(manager):
    row = manager.db.execute("SELECT id FROM jb_campaigns WHERE state='PREPARING' AND due<=? ORDER BY due LIMIT 1", (time.time(),)).fetchone()
    if row:
        await prepare(manager, row[0])
    rows = manager.db.execute("SELECT campaign FROM jb_auto_reports WHERE state='PENDING' AND due<=? ORDER BY due LIMIT 1", (time.time(),)).fetchall()
    for (ident,) in rows:
        await report(manager, ident)


async def report(manager, ident):
    from broadcast_admin import EXCLUSION_LABELS, STATE_LABELS, campaign_button
    from html import escape
    if manager.db.execute("SELECT 1 FROM jb_deliveries WHERE campaign=? AND status='SENDING'", (ident,)).fetchone():
        with manager.db:
            manager.db.execute("UPDATE jb_auto_reports SET due=? WHERE campaign=?", (time.time() + 1, ident))
        return
    if not manager.admins:
        with manager.db:
            manager.db.execute("UPDATE jb_auto_reports SET due=? WHERE campaign=?", (time.time() + 60, ident))
        return
    complete = True
    for owner in sorted(manager.admins):
        if not manager.db.execute("SELECT 1 FROM journal_accounts WHERE user_id=?", (owner,)).fetchone():
            complete = False
            continue
        campaign = manager.get(owner, ident)
        stats = manager.stats(owner, ident)
        counts = stats["counts"]
        blocks = [
            f"✅ <b>Telegram Journal</b> · <code>{escape(campaign['version'])}</code>",
            "<i>Установка подтверждена</i>",
            "",
            "\n".join([
                f"<blockquote><b>Рассылка · {escape(STATE_LABELS.get(campaign['state'], campaign['state']))}</b>",
                f"Получателей: <b>{stats['total']}</b> · принято API: <b>{counts.get('API_ACCEPTED', 0)}</b>",
                f"Ошибок: {counts.get('FAILED', 0)} · неопределённых: {counts.get('UNKNOWN_DELIVERY', 0)}",
                f"Время: {stats['seconds']:.0f} с · ID: <code>{ident}</code></blockquote>",
            ]),
        ]
        if campaign["state"] == "COMPLETED_WITH_ZERO_RECIPIENTS":
            zero_lines = ["Подходящих получателей нет; массовая доставка не выполнялась."]
            zero_lines += [f"• {EXCLUSION_LABELS.get(k, escape(k))}: {v}"
                           for k, v in stats["audience"].get("excluded", {}).items() if v]
            blocks += ["", "<blockquote>" + "\n".join(zero_lines) + "</blockquote>"]
        payload = {"text": "\n".join(blocks), "parse_mode": "HTML",
                   "link_preview_options": {"is_disabled": True},
                   "reply_markup": {"inline_keyboard":
                   [[campaign_button(owner, "📊 Подробнее", campaign, "status")]]}}
        def enqueue_once(account):
            store = account.store
            with store.db:
                if not store.get("jb_report_enqueued", ident):
                    store.send("sendMessage", chat_id=owner, **payload)
                    store.put(True, "jb_report_enqueued", ident)
        await manager.runtime.work(owner, enqueue_once)
    with manager.db:
        manager.db.execute("UPDATE jb_auto_reports SET state=?,due=? WHERE campaign=?",
                           ("DONE" if complete else "PENDING", time.time() + 60, ident))
