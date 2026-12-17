"""Encrypted task lifecycle; legacy reminder projection makes code rollback readable."""

import hashlib
import json
import re
import secrets
import time
from dataclasses import asdict
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from journal_nlp import (
    classify,
    temporal,
    action_text,
    normalize,
    CANCEL,
    DONE,
    MOVE,
    CONFIRM,
)

ACTIVE = {"PENDING", "NEEDS_CONFIRMATION", "SCHEDULED"}
LABELS = {
    "request": "просьба собеседника",
    "instruction": "поручение собеседника",
    "commitment": "моё обязательство",
    "joint_plan": "совместный план",
    "explicit_reminder": "явное напоминание",
    "obligation": "задача",
    "legacy": "прежнее напоминание",
}


class TaskMemoryMixin:
    def init_tasks(self):
        self.store.db.executescript("""
            CREATE TABLE IF NOT EXISTS jm_tasks(identity BLOB PRIMARY KEY,scope BLOB NOT NULL,
                data BLOB NOT NULL,deadline INTEGER NOT NULL,active INTEGER NOT NULL DEFAULT 1);
            CREATE INDEX IF NOT EXISTS jm_tasks_scope ON jm_tasks(scope,deadline);
            CREATE INDEX IF NOT EXISTS jm_tasks_active ON jm_tasks(active,deadline);
            CREATE TABLE IF NOT EXISTS jm_privacy(key BLOB PRIMARY KEY,scope BLOB NOT NULL);
            CREATE TRIGGER IF NOT EXISTS jm_disable_legacy AFTER DELETE ON state
                BEGIN
                    DELETE FROM queue WHERE id IN (SELECT d.id FROM jm_delivery d JOIN jm_tasks t ON t.identity=d.identity
                        WHERE t.scope IN (SELECT scope FROM jm_privacy WHERE key=OLD.k));
                    DELETE FROM jm_tasks WHERE scope IN (SELECT scope FROM jm_privacy WHERE key=OLD.k);
                    DELETE FROM jm_privacy WHERE key=OLD.k;
                END;
            CREATE TABLE IF NOT EXISTS jm_sources(identity BLOB PRIMARY KEY,task BLOB NOT NULL);
            CREATE INDEX IF NOT EXISTS jm_sources_task ON jm_sources(task);
            CREATE TRIGGER IF NOT EXISTS jm_source_remove AFTER DELETE ON jm_tasks
                BEGIN DELETE FROM jm_sources WHERE task=OLD.identity; END;
            CREATE TABLE IF NOT EXISTS jm_parts(source BLOB NOT NULL,task BLOB NOT NULL,PRIMARY KEY(source,task));
            CREATE TRIGGER IF NOT EXISTS jm_parts_remove AFTER DELETE ON jm_tasks
                BEGIN DELETE FROM jm_parts WHERE task=OLD.identity; END;
            CREATE TABLE IF NOT EXISTS jm_meta(name TEXT PRIMARY KEY,value INTEGER NOT NULL);
            CREATE TRIGGER IF NOT EXISTS jm_rollback_parts BEFORE DELETE ON jm_tasks
                WHEN EXISTS (SELECT 1 FROM jm_meta WHERE name='rollback245' AND value=1)
                BEGIN
                    DELETE FROM queue WHERE id IN (SELECT id FROM jm_delivery WHERE identity IN
                        (SELECT task FROM jm_parts WHERE source IN (SELECT source FROM jm_parts WHERE task=OLD.identity)));
                    DELETE FROM jm_tasks WHERE identity<>OLD.identity AND identity IN
                        (SELECT task FROM jm_parts WHERE source IN (SELECT source FROM jm_parts WHERE task=OLD.identity));
                END;
            CREATE TABLE IF NOT EXISTS jm_delivery(id INTEGER PRIMARY KEY,identity BLOB NOT NULL);
            CREATE TRIGGER IF NOT EXISTS jm_delivery_remove AFTER DELETE ON queue
                BEGIN DELETE FROM jm_delivery WHERE id=OLD.id; END;
            CREATE TABLE IF NOT EXISTS jm_tombstones(key BLOB PRIMARY KEY,scope BLOB NOT NULL,
                expires REAL NOT NULL,reason TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS jm_tombstones_expiry ON jm_tombstones(expires);
            CREATE TABLE IF NOT EXISTS jm_diagnostics(scope BLOB NOT NULL,name TEXT NOT NULL,
                value INTEGER NOT NULL,updated REAL NOT NULL,PRIMARY KEY(scope,name));
            CREATE TABLE IF NOT EXISTS jm_clear_log(identity BLOB PRIMARY KEY,generation INTEGER NOT NULL,
                cleared_at REAL NOT NULL,watermark INTEGER NOT NULL,cleared_count INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS jm_feedback(identity BLOB PRIMARY KEY,scope BLOB NOT NULL,
                data BLOB NOT NULL,created_at REAL NOT NULL,expires REAL NOT NULL);
        """)
        # 2.5.6 migration is additive and idempotent: existing tasks and
        # reminders are preserved, nothing is auto-cleared.
        with self.store.db:
            self.store.db.execute(
                "INSERT OR IGNORE INTO jm_meta(name,value) VALUES ('engine2',1)"
            )
        with self.store.db:
            self.store.db.execute("DELETE FROM jm_meta WHERE name='rollback245'")
            if not self.store.db.execute(
                "SELECT 1 FROM jm_meta WHERE name='migration1'"
            ).fetchone():
                owner = self.store.get("owner")
                for item in self.store.get("memory_pending", owner) or []:
                    value = {
                        **item,
                        "owner": owner,
                        "status": "SCHEDULED",
                        "intent": "legacy",
                        "assignee": "owner",
                        "source_name": f"Диалог {item['chat']}",
                        "created_at": int(time.time()),
                        "updated_at": int(time.time()),
                        "timezone": "Europe/Moscow",
                        "confidence": 1.0,
                        "revision": 1,
                        "related_ids": list(
                            filter(
                                None,
                                [
                                    item.get("mid"),
                                    item.get("source_mid"),
                                    item.get("related_mid"),
                                ],
                            )
                        ),
                        "temporal": {
                            "due": item["due"],
                            "precision": "exact",
                            "label": "прежний срок",
                        },
                        "notified_due": None,
                    }
                    self.write(value)
                self.store.db.execute("INSERT INTO jm_meta VALUES ('migration1',1)")
                self.checkpoint()
            else:
                old = self.store.db.execute(
                    "SELECT value FROM jm_meta WHERE name='projection'"
                ).fetchone()
                if old and old[0] != self.projection_hash():
                    # Old code may have delivered/cancelled reminders during a code rollback.
                    self.save(
                        self.store.get("owner"),
                        self.store.get("memory_pending", self.store.get("owner")) or [],
                    )

    def projection_hash(self):
        value = self.store.get("memory_pending", self.store.get("owner")) or []
        return int(
            hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()[:15],
            16,
        )

    def checkpoint(self):
        self.store.db.execute(
            "INSERT OR REPLACE INTO jm_meta VALUES ('projection',?)",
            (self.projection_hash(),),
        )

    @staticmethod
    def executor_of(item):
        value = item.get("executor")
        if value in ("OWNER", "COUNTERPART", "JOINT", "THIRD_PARTY", "UNKNOWN"):
            return value
        return {
            "owner": "OWNER",
            "peer": "COUNTERPART",
            "counterpart": "COUNTERPART",
            "joint": "JOINT",
            "third_party": "THIRD_PARTY",
        }.get(item.get("assignee"), "UNKNOWN")

    def _discard_identity_deliveries(self, identity):
        self.store.db.execute(
            "DELETE FROM queue WHERE id IN (SELECT id FROM jm_delivery WHERE identity=?)",
            (identity,),
        )
        if getattr(self.store, "ui", None):
            self.store.db.execute(
                "DELETE FROM queue WHERE id IN (SELECT id FROM ju_delivery WHERE task=?)",
                (identity,),
            )

    def rows(self, owner, chat=None, active=False, *, include_other=False):
        if self.store.get("owner") != owner:
            return []
        sql = "SELECT data FROM jm_tasks WHERE deadline>?"
        args = [int(time.time())]
        if active:
            sql += " AND active=1"
        if chat is not None:
            sql += " AND scope=?"
            args.append(self.archive.scope(owner, chat))
        values = [self.store.unpack(r[0]) for r in self.store.db.execute(sql, args)]
        if not include_other:
            # Tasks of the counterparty or a third person never appear in
            # "Мои задачи" / the owner's task manager.  An explicit manual
            # reassignment stays visible so the owner can undo it.
            values = [
                item for item in values
                if self.executor_of(item) not in ("COUNTERPART", "THIRD_PARTY")
                or item.get("user_corrected")
            ]
        return values

    @staticmethod
    def is_active_status(item, now=None):
        """Single definition of an active task status/deadline for every UI."""
        if not isinstance(item, dict):
            return False
        stamp = int(time.time() if now is None else now)
        deadline = item.get("deadline", 0)
        return (
            item.get("status") in ACTIVE
            and isinstance(deadline, (int, float))
            and not isinstance(deadline, bool)
            and deadline == deadline
            and deadline not in (float("inf"), float("-inf"))
            and deadline > stamp
        )

    def active_tasks(self, owner, chat=None, *, include_other=False, now=None):
        """Authoritative list for Tasks, bulk actions, cleanup, reminders and digest."""
        stamp = int(time.time() if now is None else now)
        result = []
        for item in self.rows(owner, chat, include_other=include_other):
            if (
                self.is_active_status(item, stamp)
                and self.active(owner, item)
                and self.archive.access.allowed(owner, item["chat"])
            ):
                result.append(item)
        return result

    # --- 2.5.6 diagnostics (aggregate counters only, never message text) ---
    def _diag_scope(self, owner):
        return self.store.index(("memory_diag", owner))

    def diag_increment(self, owner, name, amount=1, now=None):
        if self.store.get("owner") != owner:
            return
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,80}", name):
            return
        stamp = time.time() if now is None else float(now)
        self.store.db.execute(
            """INSERT INTO jm_diagnostics(scope,name,value,updated) VALUES (?,?,?,?)
               ON CONFLICT(scope,name) DO UPDATE SET value=value+excluded.value,updated=excluded.updated""",
            (self._diag_scope(owner), name, int(amount), stamp),
        )

    def diagnostics(self, owner):
        if self.store.get("owner") != owner:
            return {}
        rows = self.store.db.execute(
            "SELECT name,value FROM jm_diagnostics WHERE scope=? ORDER BY name",
            (self._diag_scope(owner),),
        ).fetchall()
        result = {name: int(value) for name, value in rows}
        result["clear_generation"] = self.clear_generation(owner)
        result["clear_watermark"] = self.clear_watermark(owner)
        result["tombstones"] = self.store.db.execute(
            "SELECT count(*) FROM jm_tombstones WHERE expires>?",
            (time.time(),),
        ).fetchone()[0]
        return result

    def clear_generation(self, owner):
        row = self.store.db.execute(
            "SELECT generation FROM jm_clear_log WHERE identity=?",
            (self.store.index(("memory_clear", owner)),),
        ).fetchone()
        return int(row[0]) if row else 0

    def clear_watermark(self, owner):
        row = self.store.db.execute(
            "SELECT watermark FROM jm_clear_log WHERE identity=?",
            (self.store.index(("memory_clear", owner)),),
        ).fetchone()
        return int(row[0]) if row else 0

    # --- 2.5.6 tombstones / anti-resurrection ---
    def _tombstone_key(self, owner, cid, chat, mid, part=0):
        parts = ("memory_tombstone", owner, cid, chat, mid)
        if part:
            parts += (part,)
        return self.store.index(parts)

    def tombstone_item(self, item, reason="cleared", now=None):
        stamp = time.time() if now is None else float(now)
        owner = item["owner"]
        cid = item.get("cid")
        chat = item.get("chat")
        mid_values = set()
        for key in ("mid", "source_mid", "related_mid"):
            if type(item.get(key)) is int:
                mid_values.add(item[key])
        mid_values.update(v for v in item.get("related_ids", []) if type(v) is int)
        expires = max(float(stamp) + 30 * 86400, float(item.get("deadline", 0) or 0))
        part = item.get("part", 0) or 0
        for mid in mid_values:
            for p in ({0, part} if part else {0}):
                self.store.db.execute(
                    "INSERT OR REPLACE INTO jm_tombstones VALUES (?,?,?,?)",
                    (self._tombstone_key(owner, cid, chat, mid, p),
                     self.archive.scope(owner, chat), expires, str(reason)[:40]),
                )
            # Legacy readers use memory_seen; keep a bounded marker too.
            try:
                self.store.put(True, "memory_seen", owner, cid, chat, mid,
                               *([part] if part else []), expires_at=int(expires))
            except (TypeError, ValueError):
                pass
        if item.get("action_key"):
            self.store.db.execute(
                "INSERT OR REPLACE INTO jm_tombstones VALUES (?,?,?,?)",
                (self.store.index(("memory_tombstone_action", owner, item["action_key"])),
                 self.archive.scope(owner, chat), expires, str(reason)[:40]),
            )

    def tombstoned(self, owner, cid, chat, mid, part=0, action_key=None):
        keys = [self._tombstone_key(owner, cid, chat, mid, part)]
        if part:
            keys.append(self._tombstone_key(owner, cid, chat, mid, 0))
        if action_key:
            keys.append(self.store.index(("memory_tombstone_action", owner, action_key)))
        placeholders = ",".join("?" for _ in keys)
        row = self.store.db.execute(
            f"SELECT 1 FROM jm_tombstones WHERE key IN ({placeholders}) AND expires>? LIMIT 1",
            (*keys, time.time()),
        ).fetchone()
        return bool(row)

    def reject_task(self, owner, item, reason="misclassified", now=None):
        """«Это не задача»: remove task, cancel deliveries, block resurrection."""
        if self.store.get("owner") != owner or not item or item.get("owner") != owner:
            return False
        with self.store.db:
            self.discard_delivery(item)
            self.tombstone_item(item, reason=reason, now=now)
            self.store.db.execute(
                "DELETE FROM jm_tasks WHERE identity=?",
                (self.store.index(("memory_task", owner, item["id"])),),
            )
            self.projection(owner)
            self.diag_increment(owner, "feedback_false_positive", 1, now)
            self.diag_increment(owner, "deleted_false_positive", 1, now)
            from memory_intent_v2 import feedback_signature

            feedback = {
                "task": item["id"],
                "action": reason,
                "reason_code": item.get("reason_code", ""),
                "created_at": float(now if now is not None else time.time()),
                "owner": owner,
                "chat": item.get("chat"),
                "cid": item.get("cid"),
                # Only a short hash of the action body is retained; no source
                # text or transcript is copied into the feedback row.
                "body_key": feedback_signature(item.get("body", "")),
            }
            self.store.db.execute(
                "INSERT OR REPLACE INTO jm_feedback VALUES (?,?,?,?,?)",
                (
                    self.store.index(("memory_feedback", owner, item["id"])),
                    self.archive.scope(owner, item["chat"]),
                    self.store.pack(feedback),
                    time.time(),
                    max(time.time() + 30 * 86400, float(item.get("deadline", 0))),
                ),
            )
        self.store.put(
            (self.store.get("memory_false_positives", owner) or 0) + 1,
            "memory_false_positives",
            owner,
        )
        return True

    def feedback_blocked(self, owner, chat, cid, text, stamp, zone):
        """Conservative per-profile guard driven by «Это не задача».

        Only an exact normalised action-body signature rejected in the same
        profile/chat/connection blocks a later automatic task; other profiles,
        chats, and differently worded real instructions are unaffected.
        """
        from journal_nlp import action_text, normalize, temporal
        from memory_intent_v2 import feedback_signature

        key = feedback_signature(normalize(action_text(text, temporal(text, stamp, zone))))
        if not key:
            return None
        scope = self.archive.scope(owner, chat)
        rows = self.store.db.execute(
            "SELECT data FROM jm_feedback WHERE scope=? AND expires>? ORDER BY rowid DESC LIMIT 200",
            (scope, time.time()),
        ).fetchall()
        for (packed,) in rows:
            data = None
            try:
                data = self.store.unpack(packed)
            except Exception:
                data = None
            if (
                isinstance(data, dict)
                and data.get("owner") == owner
                and data.get("chat") == chat
                and data.get("cid") == cid
                and data.get("body_key") == key
            ):
                return "FEEDBACK_FALSE_POSITIVE"
        return None

    def clear_all_tasks(self, owner, now=None):
        """Atomically clear all active tasks and related reminders/queues.

        Archive, settings, Story Insights, consents and morning greetings are
        separate tables/state and are never touched.  Completed/cancelled
        history rows are not active and remain only until normal retention.
        Generation/watermark plus tombstones prevent old messages from being
        re-imported after clear or code rollback.
        """
        if self.store.get("owner") != owner:
            return {"cleared": 0, "generation": 0, "watermark": 0}
        stamp = int(time.time() if now is None else now)
        cleared = []
        chats = set()
        with self.store.db:
            # Take the write lock before reading the authoritative active set;
            # otherwise a concurrent profile connection could insert an old
            # task after the SELECT and survive the clear boundary.
            if not self.store.db.in_transaction:
                self.store.db.execute("BEGIN IMMEDIATE")
            active = [
                item for item in self.rows(owner, include_other=True)
                if self.is_active_status(item, time.time())
            ]
            for item in active:
                self.discard_delivery(item)
                self.tombstone_item(item, reason="tasks_clear", now=stamp)
                self.store.db.execute(
                    "DELETE FROM jm_tasks WHERE identity=?",
                    (self.store.index(("memory_task", owner, item["id"])),),
                )
                cleared.append(item)
                chats.add(item["chat"])
                self.diag_increment(owner, "tasks_cleared", 1, stamp)
            generation = self.clear_generation(owner) + 1
            self.store.db.execute(
                """INSERT INTO jm_clear_log(identity,generation,cleared_at,watermark,cleared_count)
                   VALUES (?,?,?,?,?)
                   ON CONFLICT(identity) DO UPDATE SET generation=excluded.generation,
                     cleared_at=excluded.cleared_at,watermark=excluded.watermark,
                     cleared_count=cleared_count+excluded.cleared_count""",
                (self.store.index(("memory_clear", owner)), generation, stamp, stamp, len(cleared)),
            )
            self.diag_increment(owner, "tasks_clear_operations", 1, stamp)
            # Any pending cross-message fragments of cleared dialogs are stale.
            for chat in chats:
                self.store.forget("memory_cross_v3", owner, chat)
            self.store.forget("memory_edit", owner)
            self.projection(owner)
            self.checkpoint()
        return {"cleared": len(cleared), "generation": generation, "watermark": stamp, "chats": len(chats)}

    def cleanup_candidates(self, owner, now=None, limit=20):
        """Return probably erroneous active tasks without deleting them."""
        from reminders_engine import decide

        stamp = int(time.time() if now is None else now)
        result = []
        for item in self.active_tasks(owner, now=time.time()):
            role = "owner" if item.get("source_author_id", item.get("source_sender")) == owner else "peer"
            decision = decide(
                item.get("body", ""), role, item.get("source_message_time", item.get("created_at", stamp)),
                item.get("timezone", self.zone(owner)),
                source_type=item.get("source_type", "text"),
            )
            reason = None
            if decision.decision == "IGNORE":
                reason = decision.reason_code
            elif decision.decision in ("COMPLETE_TASK", "CANCEL_TASK", "UPDATE_TASK"):
                # A legacy task whose body is only a lifecycle/report phrase
                # («вчера отправил…, всё готово») is an invalid task source.
                reason = "LIFECYCLE_CONTEXT_NOT_TASK"
            elif decision.executor in ("COUNTERPART", "THIRD_PARTY"):
                reason = "EXECUTOR_" + decision.executor
            elif item.get("status") == "NEEDS_CONFIRMATION" and stamp - int(item.get("created_at", stamp)) > 86400:
                reason = "STALE_UNCONFIRMED_CANDIDATE"
            elif decision.temporal.precision in ("ambiguous", "invalid"):
                reason = "AMBIGUOUS_OR_INVALID_DEADLINE"
            if reason:
                result.append({**item, "cleanup_reason": reason})
        result.sort(key=lambda value: (value.get("created_at", 0), value["id"]))
        return result[:max(1, int(limit))]

    def apply_cleanup(self, owner, ident, accept=False, now=None):
        item = self.get_task(owner, ident)
        if not item:
            return False
        if not accept:
            with self.store.db:
                self.diag_increment(owner, "cleanup_kept", 1, now)
            return True
        return self.reject_task(owner, item, reason="cleanup_assistant", now=now)

    def write(self, item):
        owner = item["owner"]
        if self.store.get("owner") != owner:
            raise ValueError("Task owner mismatch")
        self.store.db.execute(
            "INSERT OR IGNORE INTO jm_privacy VALUES (?,?)",
            (
                self.store.index(("memory_enabled", owner, item["chat"])),
                self.archive.scope(owner, item["chat"]),
            ),
        )
        self.store.db.execute(
            "INSERT INTO jm_tasks VALUES (?,?,?,?,?) ON CONFLICT(identity) DO UPDATE SET data=excluded.data,deadline=excluded.deadline,active=excluded.active",
            (
                self.store.index(("memory_task", owner, item["id"])),
                self.archive.scope(owner, item["chat"]),
                self.store.pack(item),
                item["deadline"],
                int(item["status"] in ACTIVE),
            ),
        )
        # Legacy readers need an unsuffixed anchor even if the first clause was ignored.
        self.store.db.execute(
            "INSERT OR IGNORE INTO jm_sources VALUES (?,?)",
            (
                self.store.index(
                    ("memory_source", owner, item["cid"], item["chat"], item["mid"])
                ),
                self.store.index(("memory_task", owner, item["id"])),
            ),
        )
        for related in set(
            item.get("related_ids", []) + [item.get("mid"), item.get("source_mid")]
        ):
            if type(related) is int:
                self.store.db.execute(
                    "INSERT OR IGNORE INTO jm_parts VALUES (?,?)",
                    (
                        self.store.index(
                            ("memory_source", owner, item["cid"], item["chat"], related)
                        ),
                        self.store.index(("memory_task", owner, item["id"])),
                    ),
                )
        for mid in set(
            item.get("related_ids", [])
            + [item.get("mid"), item.get("source_mid"), item.get("related_mid")]
        ):
            if type(mid) is int:
                self.store.db.execute(
                    "INSERT OR IGNORE INTO jm_sources VALUES (?,?)",
                    (
                        self.store.index(
                            ("memory_source", owner, item["cid"], item["chat"], mid)
                            + (
                                (item["part"],)
                                if item.get("part") and mid == item["mid"]
                                else ()
                            )
                        ),
                        self.store.index(("memory_task", owner, item["id"])),
                    ),
                )

    def discard_delivery(self, item):
        if getattr(self.store,'ui',None):
            self.store.db.execute('DELETE FROM queue WHERE id IN (SELECT id FROM ju_delivery WHERE task=?)',
                (self.store.index(('memory_task',item['owner'],item['id'])),))
        self.store.db.execute(
            "DELETE FROM queue WHERE id IN (SELECT id FROM jm_delivery WHERE identity=?)",
            (self.store.index(("memory_task", item["owner"], item["id"])),),
        )

    def get_task(self, owner, ident):
        row = self.store.db.execute(
            "SELECT data FROM jm_tasks WHERE identity=? AND deadline>?",
            (self.store.index(("memory_task", owner, ident)), int(time.time())),
        ).fetchone()
        return (
            self.store.unpack(row[0])
            if row and self.store.get("owner") == owner
            else None
        )

    def pending(self, owner):
        return [
            item
            for item in self.active_tasks(owner)
            if item["status"] == "SCHEDULED"
        ]

    def projection(self, owner):
        values = self.pending(owner)
        if values:
            self.store.put(
                values,
                "memory_pending",
                owner,
                expires_at=max(i["deadline"] for i in values),
            )
        else:
            self.store.forget("memory_pending", owner)
        self.checkpoint()

    def save(self, owner, reminders):
        # Legacy observe() still calls this entry point. Keep IDs and scheduled data.
        ids = {i["id"] for i in reminders}
        for old in self.pending(owner):
            if old["id"] not in ids:
                self.discard_delivery(old)
                old["status"] = "CANCELLED"
                self.write(old)
        for old in reminders:
            item = self.get_task(owner, old["id"]) or {
                **old,
                "owner": owner,
                "status": "SCHEDULED",
                "intent": "legacy",
                "assignee": "owner",
                "source_name": f"Диалог {old['chat']}",
                "created_at": int(time.time()),
                "updated_at": int(time.time()),
                "timezone": "Europe/Moscow",
                "confidence": 0.99,
                "revision": 1,
                "related_ids": list(
                    filter(
                        None,
                        [old.get("mid"), old.get("source_mid"), old.get("related_mid")],
                    )
                ),
                "temporal": {
                    "due": old["due"],
                    "precision": "exact",
                    "label": self.format_time(old["due"]),
                },
                "notified_due": None,
            }
            if item.get("due") != old["due"] or item["body"] != old["body"]:
                self.discard_delivery(item)
                item.update(
                    due=old["due"], body=old["body"], revision=item["revision"] + 1
                )
            self.write(item)
        self.projection(owner)

    def disable(self, owner, chat):
        self.store.forget('memory_cross_v3',owner,chat)
        if getattr(self.store, "voice", None):
            self.store.voice.cancel(chat)
        self.store.forget("memory_enabled", owner, chat)
        for item in self.rows(owner, chat):
            self.discard_delivery(item)
        self.store.db.execute(
            "DELETE FROM jm_tasks WHERE scope=?", (self.archive.scope(owner, chat),)
        )
        self.store.forget("memory_edit", owner)
        self.projection(owner)

    def remove_sources(self, owner, chat, cid, message_ids):
        state=self.store.get('memory_cross_v3',owner,chat)
        if state and state.get('cid')==cid:
            # A deleted refinement must not be replayed after another ASR finishes.
            state['events']=[e for e in state.get('events',[]) if e['mid'] not in message_ids]
            if state['events']:
                self.store.put(state,'memory_cross_v3',owner,chat,expires_at=max(e['date'] for e in state['events'])+3600)
            else:self.store.forget('memory_cross_v3',owner,chat)
        for mid in set(message_ids):
            source = self.store.index(("memory_source", owner, cid, chat, mid))
            for row in self.store.db.execute(
                "SELECT task FROM jm_parts WHERE source=?", (source,)
            ).fetchall():
                self._discard_identity_deliveries(row[0])
                self.store.db.execute(
                    "DELETE FROM jm_tasks WHERE identity=? AND scope=?",
                    (row[0], self.archive.scope(owner, chat)),
                )
            key = self.store.index(("memory_source", owner, cid, chat, mid))
            row = self.store.db.execute(
                "SELECT task FROM jm_sources WHERE identity=?", (key,)
            ).fetchone()
            if row:
                self._discard_identity_deliveries(row[0])
                self.store.db.execute(
                    "DELETE FROM jm_tasks WHERE identity=? AND scope=?",
                    (row[0], self.archive.scope(owner, chat)),
                )
        self.projection(owner)

    def reconcile_task_state(self, owner, now=None):
        """Idempotent additive reconciliation for accounts cleared in 2.5.6 RC.

        Never deletes tasks, never recreates cleared tasks and never guesses
        ownership: active views derive only from encrypted task status plus
        the existing tombstones/watermark. Only the legacy pending projection
        is rebuilt from the authoritative active list.
        """
        stamp = int(time.time() if now is None else now)
        active = self.active_tasks(owner, include_other=True, now=stamp)
        before = self.store.get("memory_pending", owner)
        self.projection(owner)
        after = self.store.get("memory_pending", owner)
        self.diag_increment(owner, "task_state_reconciled", 1, stamp)
        return {
            "active": len(active),
            "projection_changed": before != after,
            "cleared_generation": self.clear_generation(owner),
        }

    def mode(self, owner, chat=None):
        # 2.5.6: one uniform behaviour for every profile; old stored values are
        # ignored and never alter admission.
        return "uniform"

    def zone(self, owner):
        return self.store.get("memory_timezone", owner) or "Europe/Moscow"

    def render(self, item, prefix):
        from journal_renderer import task_notification
        return task_notification(item, prefix, LABELS)

    def buttons(self, item):
        if item["status"] == "NEEDS_CONFIRMATION":
            actions = [
                ("confirm", "Подтвердить"),
                ("false_positive", "Это не задача"),
                ("more", "Подробнее"),
            ]
        else:
            actions = [
                ("done", "Выполнено"),
                ("edit", "Изменить"),
                ("more", "Подробнее"),
                ("false_positive", "Это не задача"),
            ]
        return {
            "inline_keyboard": [
                [
                    {
                        "text": label,
                        "callback_data": f"jm:{action}:{item['id']}:{item['revision']}",
                    }
                    for action, label in actions[i : i + 2]
                ]
                for i in range(0, len(actions), 2)
            ]
        }

    def notify_task(self, item, prefix=None):
        # A doubtful candidate is silent by default; users see it only when
        # they explicitly open /tasks.  No suggestion notification is queued.
        if prefix is None and item["status"] == "NEEDS_CONFIRMATION":
            return
        boundary = self.archive.queue_boundary()
        prefix = prefix or "Задача сохранена"
        payload = {"chat_id": item["owner"], "text": self.render(item, prefix)}
        if item["status"] in ACTIVE:
            payload["reply_markup"] = self.buttons(item)
        if getattr(self.store, "ui", None):
            self.store.ui.task_notify(item, prefix)
        else:
            self.store.send("sendMessage", **payload)
        self.archive.tag(
            boundary, self.archive.scope(item["owner"], item["chat"]), item["deadline"]
        )
        self.store.db.execute(
            "INSERT INTO jm_delivery SELECT id,? FROM queue WHERE id>?",
            (self.store.index(("memory_task", item["owner"], item["id"])), boundary),
        )

    def update_task(
        self, item, *, status=None, when=None, mid=None, now=None, notify=True
    ):
        if item["status"] not in ACTIVE:
            return
        self.discard_delivery(item)
        item["revision"] += 1
        item["updated_at"] = int(now or time.time())
        if mid is not None:
            item["related_ids"] = list(
                dict.fromkeys([*item.get("related_ids", []), mid])
            )[-32:]
        if status:
            item["status"] = status
        if when:
            item["temporal"] = asdict(when)
            item["due"] = when.due
            if item["status"] != "NEEDS_CONFIRMATION":
                item["status"] = "SCHEDULED" if when.due else "PENDING"
        self.write(item)
        self.projection(item["owner"])
        if notify:
            self.notify_task(
                item, "⏰ Срок обновлён" if when else "📌 Задача обновлена"
            )

    def task_command(self, owner, text):
        p = text.strip().split(maxsplit=2)
        if not p:
            return False
        command = p[0]
        if command == "/memory_mode":
            # Removed from the public registry in 2.5.6.  Legacy calls are
            # answered harmlessly and cannot switch sensitivity.
            self.store.say(
                owner,
                "В 2.5.6 пользовательские режимы чувствительности удалены. "
                "Задачи распознаются единообразно для всех профилей. "
                "Существующие задачи сохранены.",
            )
            return True
        if command == "/tasks_clear":
            self.store.say(owner, "Открой /tasks и подтверди «Очистить все задачи».")
            return True
        if command in ("/tasks", "/reminders"):
            items = [
                i
                for i in self.active_tasks(owner)
                if (
                    i["status"] == "SCHEDULED"
                    if command == "/reminders"
                    else i["status"] in ("PENDING", "NEEDS_CONFIRMATION")
                )
            ]
            items.sort(key=lambda i: i.get("due") or i["created_at"])
            self.store.say(
                owner,
                (
                    "Напоминания"
                    if command == "/reminders"
                    else "Задачи без срока и ожидающие подтверждения"
                )
                + (f" · {len(items)} (первые 20)" if items else "\nПока нет."),
            )
            for item in items[:20]:
                self.notify_task(item, "📋 Задача")
            return True
        if command == "/timezone":
            if len(p) == 2:
                try:
                    ZoneInfo(p[1])
                except (ValueError, ZoneInfoNotFoundError):
                    self.store.say(
                        owner, "Укажи IANA timezone: /timezone Europe/Moscow"
                    )
                    return True
                self.store.put(p[1], "memory_timezone", owner)
            self.store.say(
                owner,
                "Часовой пояс новых задач: "
                + self.zone(owner)
                + ". Существующие Unix-сроки не сдвигаются.",
            )
            return True
        if command in (
            "/task_done",
            "/task_cancel",
            "/task_due",
            "/task_edit",
            "/task_confirm",
            "/task_delete",
        ) or re.fullmatch(r"/forget_[0-9a-f]{12}", command):
            ident = (
                command[8:]
                if command.startswith("/forget_")
                else p[1]
                if len(p) > 1
                else ""
            )
            item = self.get_task(owner, ident)
            if not item or not self.active(owner, item):
                self.store.say(owner, "Задача недоступна. /tasks или /reminders")
                return True
            if command == "/task_delete":
                with self.store.db:
                    self.discard_delivery(item)
                    self.tombstone_item(item, reason="task_delete", now=time.time())
                    self.store.db.execute(
                        "DELETE FROM jm_tasks WHERE identity=?",
                        (self.store.index(("memory_task", owner, item["id"])),),
                    )
                    self.diag_increment(owner, "tasks_deleted_by_command", 1)
                    self.projection(owner)
                self.store.say(owner, "Задача удалена.")
                return True
            if item["status"] not in ACTIVE:
                self.store.say(owner, "Задача уже завершена или отменена.")
                return True
            if command in ("/task_done", "/task_cancel") or command.startswith(
                "/forget_"
            ):
                self.update_task(
                    item,
                    status="COMPLETED" if command == "/task_done" else "CANCELLED",
                    notify=False,
                )
                self.store.say(
                    owner,
                    "Задача выполнена."
                    if command == "/task_done"
                    else "Напоминание отменено.",
                )
            elif command == "/task_confirm":
                self.update_task(
                    item, status="SCHEDULED" if item.get("due") else "PENDING"
                )
            elif command == "/task_edit" and len(p) == 3:
                item["body"] = p[2][:400]
                self.update_task(item)
            elif command == "/task_due" and len(p) == 3:
                when = temporal(p[2], int(time.time()), self.zone(owner))
                if when.due and time.time() < when.due < item["deadline"]:
                    self.update_task(item, when=when)
                else:
                    self.store.say(
                        owner,
                        "Срок не определён или выходит за хранение. Пример: /task_due ID завтра в 17:00",
                    )
            else:
                self.store.say(
                    owner,
                    f"Формат: {command} ID"
                    + (
                        " новый текст/срок"
                        if command in ("/task_due", "/task_edit")
                        else ""
                    ),
                )
            return True
        return False

    def callback(self, owner, query):
        if not isinstance(query, dict):
            return
        sender = query.get("from") if isinstance(query.get("from"), dict) else {}
        message = query.get("message") if isinstance(query.get("message"), dict) else {}
        chat = message.get("chat") if isinstance(message.get("chat"), dict) else {}
        data = query.get("data")
        if (
            self.store.get("owner") != owner
            or sender.get("id") != owner
            or chat.get("id") != owner
            or not isinstance(data, str)
            or not isinstance(query.get("id"), str)
        ):
            return
        if data.startswith("jmode:"):
            self.store.send(
                "answerCallbackQuery",
                callback_query_id=query["id"],
                text="Режимы чувствительности удалены в 2.5.6.",
                _journal_owner=owner,
            )
            return
        match = re.fullmatch(
            r"jm:(done|cancel|due|snooze|confirm|false_positive|more|edit):([0-9a-f]{12}):(\d{1,8})",
            data,
        )
        response = "Эта задача больше не активна."
        if match:
            action, ident, revision = match.groups()
            item = self.get_task(owner, ident)
            active_item = bool(item and self.active(owner, item) and self.is_active_status(item))
            if active_item and item["revision"] != int(revision):
                response = "Задача уже изменена. Открой /tasks."
            elif active_item:
                if action == "due":
                    self.store.say(owner, f"Отправь /task_due {ident} завтра в 17:00")
                    response = "Укажи новый срок в команде."
                elif action == "edit":
                    self.store.say(owner, f"Отправь /task_edit {ident} новый текст задачи")
                    response = "Укажи новый текст в команде."
                elif action == "more":
                    when = (item.get("temporal") or {}).get("label", "не указан")
                    lines = [self.render(item, "Задача"), "Срок: " + str(when)]
                    buttons = [
                        [{"text": "Отложить на час", "callback_data": f"jm:snooze:{ident}:{revision}"},
                         {"text": "Отменить", "callback_data": f"jm:cancel:{ident}:{revision}"}],
                    ]
                    if item["status"] != "NEEDS_CONFIRMATION":
                        buttons.insert(0, [
                            {"text": "Изменить срок", "callback_data": f"jm:due:{ident}:{revision}"},
                            {"text": "Верно", "callback_data": f"jm:confirm:{ident}:{revision}"},
                        ])
                    self.store.send(
                        "sendMessage", chat_id=owner, text="\n".join(lines),
                        reply_markup={"inline_keyboard": buttons},
                    )
                    response = "Подробнее открыто."
                elif action == "snooze":
                    when = temporal("через час", int(time.time()), self.zone(owner))
                    if when.due < item["deadline"]:
                        self.update_task(item, when=when)
                        response = "Отложено на час."
                elif action == "false_positive":
                    self.reject_task(owner, item, reason="misclassified", now=time.time())
                    response = "Задача удалена и отмечена как не задача."
                else:
                    item["feedback"] = {
                        "cancel": "cancelled_by_user",
                        "done": "completed_by_user",
                        "confirm": "confirmed_by_user",
                    }.get(action, action)
                    status = {
                        "done": "COMPLETED",
                        "cancel": "CANCELLED",
                        "confirm": "SCHEDULED" if item.get("due") else "PENDING",
                    }[action]
                    self.update_task(item, status=status, notify=action == "confirm")
                    response = "Готово."
        self.store.send(
            "answerCallbackQuery",
            callback_query_id=query["id"],
            text=response,
            _journal_owner=owner,
        )

    def observe(self, owner, message, policy, now, kind="business_message"):
        from memory_context_v3 import CrossMessageContext
        context=CrossMessageContext(self,owner,message,policy,now)
        if kind=='business_message' and context.handle():
            self.last_reason=context.reason
            return
        from memory_multitask import segments, action_key
        parts=segments(message.get("text"));chat=message["chat"]["id"]
        self._group_notify_items = [] if len(parts) > 1 else None
        old=[i for i in self.rows(owner,chat) if i["cid"]==message["business_connection_id"] and i.get("source_mid",i["mid"])==message["message_id"]]
        keys=[];counts={}
        for segment in parts:
            key=action_key(segment.text,message.get("edit_date",message.get("date",now)),self.zone(owner)) if isinstance(segment.text,str) else ''
            ordinal=counts.get(key,0);counts[key]=ordinal+1;keys.append(key+':'+str(ordinal))
        claimed=set();protected={i["id"] for i in old if i.get("action_key") in keys}
        for index,(segment,key) in enumerate(zip(parts,keys)):
            part=dict(message,text=segment.text,_journal_part=index,_journal_multitask=len(parts)>1,
                      _journal_action_key=key,_journal_temporal_binding=segment.binding)
            if kind=="edited_business_message" and old:
                match=next((i for i in old if i.get("action_key")==key and i["id"] not in claimed),None)
                if match is None:
                    match=next((i for i in old if i.get("part",0)==index and i["id"] not in claimed and i["id"] not in protected),None)
                if match:
                    part["_journal_forced_task"]=match["id"];claimed.add(match["id"])
                else:part["_journal_new_edit_action"]=True
            self._observe_one(owner,part,policy,now,kind)
        if kind=="edited_business_message" and old:
            for item in old:
                if item["id"] not in claimed and item["status"] in ACTIVE:
                    self.update_task(item,status="CANCELLED",mid=message["message_id"],now=now)
        self._flush_group_notify(owner, chat)
        if kind=='business_message':context.after()

    def _created_notify(self, item, message):
        if message.get("_journal_multitask") and getattr(self, "_group_notify_items", None) is not None:
            if item["status"] != "NEEDS_CONFIRMATION":
                self._group_notify_items.append(item)
            return
        self.notify_task(item)

    def _flush_group_notify(self, owner, chat):
        items = getattr(self, "_group_notify_items", None)
        self._group_notify_items = None
        if not items:
            return
        self.notify_group(owner, items)

    def notify_group(self, owner, items):
        """One grouped card for all tasks extracted from one message."""
        from html import escape as html_escape
        if self.store.get("owner") != owner or not items:
            return
        lines = ["Задача сохранена · несколько действий"]
        for index, item in enumerate(items, 1):
            when = (item.get("temporal") or {}).get("label") or "не указан"
            source = item.get("source_name") or "Диалог"
            lines.append(f"{index}. {item['body']}")
            lines.append(f"Срок: {when} · Источник: {source}")
        body = "\n".join(lines)
        boundary = self.archive.queue_boundary()
        if getattr(self.store, "ui", None):
            from journal_renderer import Card, button
            deadline = max(int(i.get("deadline", 0)) for i in items)
            token, state = self.store.ui.new(owner, "tasks", view="all", deadline=deadline, grouped=True)
            state["source_chats"] = sorted({i["chat"] for i in items})
            card = Card(html_escape(body), [[button("Открыть задачи", self.store.ui.cb(token, state, "view.all"))]])
            self.store.ui.send(owner, card, state=state)
        else:
            self.store.send("sendMessage", chat_id=owner, text=body)
        self.archive.tag(boundary, self.archive.scope(owner, items[0]["chat"]),
                         max(int(i.get("deadline", 0)) for i in items))
        # UI cards are linked through ju_delivery (composite key id,task) by
        # store.ui.send.  The legacy jm_delivery table has a single identity
        # per queue id, so for the non-UI fallback we link the primary item
        # only; clearing/rejecting any UI task still removes the card.
        if not getattr(self.store, "ui", None):
            self.store.db.execute(
                "INSERT INTO jm_delivery SELECT id,? FROM queue WHERE id>?",
                (self.store.index(("memory_task", owner, items[0]["id"])), boundary),
            )

    def _observe_one(self, owner, message, policy, now, kind="business_message"):
        chat = message["chat"]["id"]
        cid = message["business_connection_id"]
        stamp = message.get("date")
        mid = message.get("message_id")
        part = message.get("_journal_part", 0)
        enabled = self.enabled_since(owner, chat)
        sender = (message.get("from") or {}).get("id")
        text = message.get("text")
        if (
            sender not in (owner, chat)
            or self.restricted(message)
            or not isinstance(text, str)
            or type(stamp) is not int
            or type(mid) is not int
            or mid <= 0
            or not max(enabled, policy["since"]) <= stamp <= now
            or not self.archive.access.allowed(owner, chat)
        ):
            return
        temporal_stamp = (
            message.get("edit_date", stamp)
            if kind == "edited_business_message"
            else stamp
        )
        if type(temporal_stamp) is not int or not stamp <= temporal_stamp <= now:
            return
        # Cleared tasks and old replayed sources must never be resurrected.
        watermark = self.clear_watermark(owner)
        if watermark and stamp < watermark and not message.get("_journal_forced_task"):
            self.diag_increment(owner, "blocked_before_clear_watermark", 1, now)
            return
        if self.tombstoned(
            owner, cid, chat, mid, part, message.get("_journal_action_key")
        ) and not message.get("_journal_forced_task"):
            self.diag_increment(owner, "blocked_by_tombstone", 1, now)
            return
        if not message.get("_journal_forced_task") and self.feedback_blocked(
            owner, chat, cid, text, temporal_stamp, self.zone(owner)
        ):
            self.diag_increment(owner, "feedback_blocked_similar", 1, now)
            self.last_reason = "FEEDBACK_FALSE_POSITIVE"
            return
        from dataclasses import replace as dc_replace
        from journal_nlp import Decision as LegacyDecision
        from reminders_engine import decide as engine_decide

        role = "owner" if sender == owner else "peer"
        engine = engine_decide(
            text, role, temporal_stamp, self.zone(owner),
            source_type=message.get("source_type", "text"),
        )
        when = engine.temporal
        if message.get("_journal_temporal_binding") == "ambiguous":
            when = dc_replace(when, due=None, end=None, precision="unknown",
                              label="Уточни, к какому действию относится время")
        legacy_map = {
            "CREATE_TASK": "create", "DEFER_DECISION": "suggest", "IGNORE": "ignore",
            "UPDATE_TASK": "context", "COMPLETE_TASK": "context", "CANCEL_TASK": "context",
        }
        legacy_decision = legacy_map.get(engine.decision, "ignore")
        legacy_intent = engine.intent
        if engine.decision == "COMPLETE_TASK":
            legacy_intent = "complete"
        elif engine.decision == "CANCEL_TASK":
            legacy_intent = "cancel"
        elif engine.decision == "UPDATE_TASK" and legacy_intent not in ("reschedule", "confirmation"):
            legacy_intent = "reschedule"
        decision = LegacyDecision(
            intent=legacy_intent,
            assignee=engine.assignee,
            action=engine.action,
            confidence=engine.confidence,
            decision=legacy_decision,
            reason=engine.reason_code,
        )
        if message.get("_journal_needs_confirmation") and decision.decision == "create":
            decision = dc_replace(
                decision, decision="suggest", reason="ASR_CONFIRMATION_REQUIRED"
            )
            engine = dc_replace(
                engine, decision="DEFER_DECISION", reason_code="ASR_CONFIRMATION_REQUIRED",
                defer_until=int(now) + 1800, requires_confirmation=True,
            )
        self.last_reason = decision.reason or decision.intent.upper()
        self.diag_increment(owner, "decision_" + engine.decision, 1, now)
        self.diag_increment(owner, "executor_" + engine.executor, 1, now)
        if engine.metadata.get("llm_status") not in (None, "not_used"):
            self.diag_increment(owner, "llm_" + str(engine.metadata["llm_status"]), 1, now)
        from reminders_shadow import record as shadow_record
        shadow_record(self, owner, text, role, temporal_stamp, self.zone(owner), engine)
        from memory_eligibility import exclusion as semantic_exclusion
        exclusion_reason = semantic_exclusion(text)
        if engine.metadata.get("owned_responsibility"):
            exclusion_reason = None
        # Прошедшая форма «поручили» описывает получение обязательства.
        # Вложенный инфинитив уже проверен отдельно.
        owned = (sender == owner and decision.decision == "create"
                 and decision.reason in {"EXPLICIT_RESPONSIBILITY", "OWNED_DELIVERABLE"}
                 and exclusion_reason in {"PAST_NARRATION_NO_INDEPENDENT_ACTION",
                                          "PRESENT_OR_PAST_REPORT", "NO_FUTURE_COMMITMENT"})
        if exclusion_reason and not owned:
            return  # The same exclusion also blocks deadline/lifecycle/context mutation.
        items = [i for i in self.rows(owner, chat, active=True) if i["cid"] == cid]
        packed = self.store.db.execute(
            """SELECT t.data FROM jm_sources s JOIN jm_tasks t ON t.identity=s.task
            WHERE s.identity=? AND t.deadline>?""",
            (
                self.store.index(
                    ("memory_source", owner, cid, chat, mid) + ((part,) if part else ())
                ),
                now,
            ),
        ).fetchone()
        source = [self.store.unpack(packed[0])] if packed else []
        if message.get("_journal_forced_task"):
            forced=self.get_task(owner,message["_journal_forced_task"])
            source=[forced] if forced else []
        elif message.get("_journal_new_edit_action"):
            source=[]
        if source:
            if kind == "edited_business_message" and source[0]["status"] in ACTIVE:
                item = source[0]
                previous_binding=item.get("temporal_binding","local")
                item["action_key"]=message.get("_journal_action_key",item.get("action_key"))
                item["temporal_binding"]=message.get("_journal_temporal_binding","local")
                if decision.intent in ("negation", "cancel"):
                    self.update_task(item, status="CANCELLED", mid=mid, now=now)
                elif decision.decision in ("create", "suggest"):
                    body = action_text(text, when)
                    if (item["body"] == body and item.get("due") == when.due
                            and previous_binding==item["temporal_binding"]
                            and item.get("temporal",{}).get("precision")==when.precision):
                        return
                    item["body"] = body
                    item.update(executor=engine.executor, reason_code=engine.reason_code)
                    if when.due is None or now < when.due < item["deadline"]:
                        self.update_task(item, when=when, mid=mid, now=now)
            return
        if kind == "edited_business_message" and not message.get("_journal_new_edit_action"):
            return  # No retroactive import when the original event never produced a task.
        if not message.get("_journal_new_edit_action") and self.store.get(
            "memory_seen", owner, cid, chat, mid, *([part] if part else [])
        ):
            return
        reply = message.get("reply_to_message") or {}
        reply_mid = reply.get("message_id") if isinstance(reply, dict) else None
        if reply and (
            not isinstance(reply, dict)
            or self.restricted(reply)
            or (reply.get("chat") or {}).get("id") != chat
            or reply.get("business_connection_id", cid) != cid
        ):
            return
        related = [
            i for i in items if reply_mid and reply_mid in i.get("related_ids", [])
        ]
        count, hours = self.context_settings(owner, chat)
        recent = [
            i for i in items if 0 <= stamp - i["updated_at"] <= min(hours * 3600, 3600)
        ]
        # Count all intervening messages, not just tasks; unrelated conversation consumes the window.
        window = {
            self.store.unpack(r[0])["message_id"]
            for r in self.store.db.execute(
                """
            SELECT v.data FROM ja_messages m JOIN ja_versions v ON v.id=m.latest
            WHERE m.scope=? AND m.deleted=0 AND m.retain_until>? AND m.sent_sort>=?
            ORDER BY m.sent_sort DESC,m.id DESC LIMIT ?""",
                (
                    self.archive.scope(owner, chat),
                    now,
                    stamp - min(hours * 3600, 3600),
                    min(count, 6),
                ),
            )
        }
        recent = [i for i in recent if set(i["related_ids"]) & window]
        from memory_eligibility import time_fragment, context_admissible

        temporal_fragment = time_fragment(text)
        if decision.decision == "context" and not context_admissible(
            text, decision.intent
        ):
            return
        if message.get("_journal_needs_confirmation") and (
            decision.decision == "context" or temporal_fragment
        ):
            return
        contextual = (
            decision.decision == "context"
            or when.precision != "none"
            and temporal_fragment
        )
        if contextual:
            candidates = related if reply_mid else recent
            if len(candidates) == 1:
                item = candidates[0]
                if not reply_mid and decision.intent in (
                    "cancel",
                    "complete",
                    "reschedule",
                ):
                    # A different named object is a different topic, even if only
                    # one nearby task exists. Bare "отбой/готово" can still link.
                    from journal_nlp import morphology

                    def nouns(value):
                        result = set()
                        for word in re.findall(r"[а-я]+", normalize(value)):
                            variants = morphology(word)
                            if (
                                variants
                                and variants[0][1] == "NOUN"
                                and variants[0][0]
                                not in (
                                    "задача",
                                    "вопрос",
                                    "отбой",
                                    "отмена",
                                    "час",
                                    "минута",
                                    "день",
                                    "время",
                                    "срок",
                                    "неделя",
                                    "месяц",
                                    "понедельник",
                                    "вторник",
                                    "среда",
                                    "четверг",
                                    "пятница",
                                    "суббота",
                                    "воскресенье",
                                )
                            ):
                                result.add(variants[0][0])
                        return result

                    subject = nouns(text)
                    if subject and not subject <= nouns(item["body"]):
                        return
                if decision.intent == "cancel":
                    self.update_task(item, status="CANCELLED", mid=mid, now=now)
                elif decision.intent == "complete":
                    if sender == owner or "уже забрали" in normalize(text):
                        self.update_task(item, status="COMPLETED", mid=mid, now=now)
                elif (
                    decision.intent == "confirmation"
                    and sender == owner
                    and not re.search(r"\bпо\b", text)
                ):
                    # Fall through to archive resolver if other dated proposals make a bare reply ambiguous.
                    competing = self.store.db.execute(
                        """SELECT v.data FROM ja_messages m JOIN ja_versions v ON v.id=m.latest
                        WHERE m.scope=? AND m.deleted=0 AND m.sent_sort>=? ORDER BY m.id DESC LIMIT ?""",
                        (
                            self.archive.scope(owner, chat),
                            stamp - min(hours * 3600, 3600),
                            min(count, 6),
                        ),
                    ).fetchall()
                    proposals = [self.store.unpack(r[0]) for r in competing]
                    other = any(
                        d["message_id"] not in item["related_ids"] + [mid]
                        and temporal(
                            d.get("message_text") or "", d["sent_at"], self.zone(owner)
                        ).precision
                        != "none"
                        for d in proposals
                    )
                    if other:
                        return
                    if re.search(r"(?:беру|возьму).*на себя|займусь этим|это на мне",normalize(text)):
                        item["assignee"] = "owner"
                    self.update_task(
                        item,
                        status="SCHEDULED" if item.get("due") else "PENDING",
                        mid=mid,
                        now=now,
                    )
                elif when.precision != "none" and (temporal_fragment or reply_mid):
                    combined = temporal(
                        (item.get("temporal_expression", "") + " " + text).strip(),
                        stamp,
                        self.zone(owner),
                    )
                    if (
                        when.due
                        and combined.due
                        and now < combined.due < item["deadline"]
                    ):
                        item["temporal_expression"] = combined.expression
                        self.update_task(item, when=combined, mid=mid, now=now)
                if not (
                    decision.intent == "confirmation" and re.search(r"\bпо\b", text)
                ):
                    return
            if sender != owner or decision.intent != "confirmation":
                return
        # Keep proven exact owner/reply parsing and configurable historical context.
        body = action_text(text, when)
        duplicate = [
            i
            for i in recent
            if normalize(i["body"]) == normalize(body) and i.get("due") == when.due
        ]
        if duplicate and decision.decision in ("create", "suggest"):
            duplicate[0]["related_ids"] = list(
                dict.fromkeys([*duplicate[0]["related_ids"], mid])
            )[-32:]
            self.write(duplicate[0])
            self.projection(owner)
            return
        if (
            sender == owner
            and not message.get("source_type") == "voice"
            and not message.get("_journal_multitask")
            and self.zone(owner) == "Europe/Moscow"
            and (
                decision.decision == "create"
                or decision.intent in ("joint_plan", "confirmation")
            )
        ):
            if len(self.rows(owner, active=True)) >= 200:
                return
            before = {i["id"] for i in self.pending(owner)}
            boundary = self.archive.queue_boundary()
            super().observe(owner, message, policy, now)
            added = [i for i in self.pending(owner) if i["id"] not in before]
            if added:
                self.store.db.execute("DELETE FROM queue WHERE id>?", (boundary,))
                for item in added:
                    # An older undated proposal may be outside the nearby window but
                    # found by explicit topic confirmation. Promote it, don't fork it.
                    for original in items:
                        if original["status"] in (
                            "PENDING",
                            "NEEDS_CONFIRMATION",
                        ) and set(original["related_ids"]) & set(item["related_ids"]):
                            self.discard_delivery(original)
                            self.store.db.execute(
                                "DELETE FROM jm_tasks WHERE identity=?",
                                (self.store.index(("memory_task", owner, item["id"])),),
                            )
                            item.update(
                                id=original["id"],
                                revision=original["revision"] + 1,
                                related_ids=list(
                                    dict.fromkeys(
                                        original["related_ids"] + item["related_ids"]
                                    )
                                ),
                            )
                            break
                    from memory_eligibility import eligibility

                    checked = eligibility(
                        item["body"],
                        "owner",
                        __import__("journal_nlp").Decision(
                            decision.intent
                            if decision.decision == "create"
                            else "obligation",
                            "owner",
                            item["body"],
                            0.95,
                            "create",
                        ),
                        self.mode(owner, chat),
                        True,
                    )
                    if checked.decision not in ("create", "suggest"):
                        self.store.db.execute(
                            "DELETE FROM jm_tasks WHERE identity=?",
                            (self.store.index(("memory_task", owner, item["id"])),),
                        )
                        continue
                    item.update(
                        intent=decision.intent
                        if decision.decision == "create"
                        else "joint_plan",
                        executor=engine.executor,
                        reason_code=engine.reason_code,
                        deferred_until=engine.defer_until,
                        group_key=f"{cid}:{chat}:{message.get('source_mid', mid)}",
                        source_name=self.source_name(message),
                        source_sender=sender,
                        temporal_expression=when.expression,
                    )
                    self.write(item)
                    self._created_notify(item, message)
                self.projection(owner)
                return
        if decision.decision not in ("create", "suggest"):
            return
        if decision.assignee not in ("owner", "joint", "unknown"):
            return
        if len(self.rows(owner, active=True)) >= 200:
            return
        deadline = stamp + policy["days"] * 86400
        if (
            deadline <= now
            or when.precision in ("invalid", "ambiguous")
            or when.due
            and not now < when.due < deadline
        ):
            return
        body = action_text(text, when)
        identical = [
            i
            for i in recent
            if normalize(i["body"]) == normalize(body) and i.get("due") == when.due
        ]
        if identical:
            self.update_task(identical[0], mid=mid, now=now, notify=False)
            return
        if (
            decision.decision == "suggest"
            and sum(
                i["status"] == "NEEDS_CONFIRMATION"
                for i in self.rows(owner, active=True)
            )
            >= 20
        ):
            return
        from memory_v5 import feedback_signal
        signal = feedback_signal(self.rows(owner, chat), owner, chat, cid, decision.intent, now)
        ident = secrets.token_hex(6)
        status = (
            "NEEDS_CONFIRMATION"
            if decision.decision == "suggest" or when.precision == "unknown"
            else "SCHEDULED"
            if when.due
            else "PENDING"
        )
        item = {
            "id": ident,
            "owner": owner,
            "chat": chat,
            "cid": cid,
            "mid": mid,
            "source_mid": mid,
            "part": part,
            "feedback_shadow": signal,
            "action_key":message.get("_journal_action_key"),
            "temporal_binding":message.get("_journal_temporal_binding","local"),
            "source_type": message.get("source_type", "text"),
            "source_message_time": stamp,
            "source_author_id": sender,
            "recipient_id": owner if sender != owner else chat,
            **{
                k: message[k]
                for k in (
                    "source_type",
                    "audio_duration",
                    "asr_provider",
                    "asr_model",
                    "transcript_status",
                )
                if k in message
            },
            "related_mid": None,
            "related_ids": [mid],
            "body": body,
            "due": when.due,
            "deadline": deadline,
            "status": status,
            "intent": decision.intent,
            "assignee": decision.assignee,
            "executor": engine.executor,
            "reason_code": engine.reason_code,
            "deferred_until": engine.defer_until,
            "group_key": f"{cid}:{chat}:{message.get('source_mid', mid)}",
            "reply_to_mid": reply_mid if "reply_mid" in locals() else None,
            "source_name": self.source_name(message),
            "timezone": self.zone(owner),
            "source_sender": sender,
            "created_at": int(now),
            "updated_at": stamp,
            "confidence": decision.confidence,
            "revision": 1,
            "temporal": asdict(when),
            "temporal_expression": when.expression,
            "notified_due": None,
        }
        self.write(item)
        self.projection(owner)
        self.store.put(
            True,
            "memory_seen",
            owner,
            cid,
            chat,
            mid,
            *([part] if part else []),
            expires_at=deadline,
        )
        self._created_notify(item, message)

    @staticmethod
    def source_name(message):
        chat = message["chat"]
        name = chat.get("title") or " ".join(
            filter(None, (chat.get("first_name"), chat.get("last_name")))
        )
        if chat.get("username"):
            name = (name + " " if name else "") + "@" + chat["username"]
        return name[:100] if name else f"Диалог {chat['id']}"

    def step(self, now):
        owner = self.store.get("owner")
        if not owner:
            return 25
        with self.store.db:
            self.store.db.execute("DELETE FROM jm_tasks WHERE deadline<=?", (now,))
            self.store.db.execute("DELETE FROM jm_tombstones WHERE expires<=?", (now,))
            self.store.db.execute("DELETE FROM jm_feedback WHERE expires<=?", (now,))
            self.store.db.execute(
                "DELETE FROM queue WHERE id IN (SELECT id FROM jm_delivery WHERE identity NOT IN (SELECT identity FROM jm_tasks))"
            )
            changed = False
            for item in self.rows(owner, active=True):
                if not self.active(owner, item):
                    continue
                if (
                    item["status"] == "SCHEDULED"
                    and item["due"] <= now
                    and item.get("notified_due") != item["due"]
                ):
                    self.discard_delivery(item)
                    item["notified_due"] = item["due"]
                    item["status"] = "PENDING"
                    item["due"] = None
                    item["revision"] += 1
                    self.write(item)
                    self.notify_task(item, "⏰ Напоминание")
                    changed = True
            if changed:
                self.projection(owner)
        return min(
            (
                max(1, i["due"] - now)
                for i in self.pending(owner)
                if self.active(owner, i)
            ),
            default=25,
        )
