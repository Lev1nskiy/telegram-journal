"""Per-profile encrypted voice admission and durable jobs; shared existing Memory only."""

import secrets
import time
from dataclasses import replace
from voice_asr import VoiceConfig, FreeTierQuotaManager

ACTIVE_VOICE = ("PENDING", "PROCESSING", "WAITING_FOR_QUOTA", "TRANSCRIBED")


class VoiceProfile:
    def __init__(self, store, root, config=None):
        self.store, self.config = store, config or VoiceConfig.environment()
        self.root = root
        store.db.executescript("""CREATE TABLE IF NOT EXISTS jv_jobs(id BLOB PRIMARY KEY,scope BLOB NOT NULL,data BLOB NOT NULL,state TEXT NOT NULL,due REAL NOT NULL,expires REAL NOT NULL,lease REAL NOT NULL DEFAULT 0);
        CREATE INDEX IF NOT EXISTS jv_due ON jv_jobs(state,due);
        CREATE TABLE IF NOT EXISTS jv_privacy(key BLOB PRIMARY KEY,scope BLOB NOT NULL);
        CREATE TRIGGER IF NOT EXISTS jv_memory_off AFTER DELETE ON state
        BEGIN
          DELETE FROM jv_jobs WHERE scope IN (SELECT scope FROM jv_privacy WHERE key=OLD.k);
          DELETE FROM jv_privacy WHERE key=OLD.k;
        END;""")

    def cleanup(self, now):
        self.store.db.execute("DELETE FROM jv_jobs WHERE expires<=?", (now,))
        for key, blob in self.store.db.execute(
            "SELECT id,data FROM jv_jobs WHERE state IN ('PENDING','WAITING_FOR_QUOTA','PROCESSING') LIMIT 20"
        ).fetchall():
            value = self.store.unpack(blob)
            if not self.allowed(value["message"], now):
                self.finish(key, "RESTRICTED")

    def owner(self):
        return self.store.get("owner")

    def command(self, owner, text):
        if self.owner() != owner:
            return True
        p = text.split()
        cmd = p[0] if p else ""
        if cmd not in ("/voice_status", "/voice_on", "/voice_off"):
            return False
        if cmd == "/voice_status":
            import os

            reason = (
                getattr(self, "provider_state", None)
                or self.config.unavailable(os.environ.get("GROQ_API_KEY", ""))
                or "READY_AFTER_DIALOG_PERMISSION"
            )
            counts = dict(
                self.store.db.execute(
                    "SELECT state,count(*) FROM jv_jobs GROUP BY state"
                )
            )
            self.store.say(
                owner,
                "Voice · Groq / "
                + self.config.model
                + " · "
                + reason
                + "\nВаши задания: "
                + ", ".join(k + ": " + str(v) for k, v in counts.items())
                + "\nПередаются только разрешенные обычные голосовые. /voice_on ID /voice_off ID. Согласие собеседника: /voice_allow в исходном диалоге; отзыв: /voice_revoke.",
            )
            return True
        if len(p) != 2 or not p[1].isdigit():
            self.store.say(owner, "Формат: " + cmd + " ID_чата")
            return True
        chat = int(p[1])
        policy = self.store.archive.policy(owner, chat)
        if cmd == "/voice_off":
            self.store.forget("voice_owner", owner, chat)
            self.cancel(chat)
            self.store.say(
                owner,
                "Облачная обработка диалога выключена, ожидающие задания отменены.",
            )
            return True
        if not self.store.archive.access.allowed(owner, chat) or not self.store.get(
            "memory_enabled", owner, chat
        ):
            self.store.say(
                owner, "Нужен доступный диалог с включенным Memory. /dialogs"
            )
            return True
        self.store.put(
            {"at": int(time.time()), "cid": policy["cid"]}, "voice_owner", owner, chat
        )
        self.store.say(
            owner,
            "Вы разрешили отправлять ваши обычные голосовые из этого диалога в Groq для задач. Для речи собеседника он должен сам отправить /voice_allow здесь в исходном диалоге. Только новые сообщения, срок разрешения 30 дней. /voice_off ID прекращает обработку.",
        )
        return True

    def cancel(self, chat):
        scope = self.store.archive.scope(self.owner(), chat)
        keys = [
            row[0]
            for row in self.store.db.execute(
                "SELECT id FROM jv_jobs WHERE scope=?", (scope,)
            )
        ]
        self.store.db.execute("DELETE FROM jv_jobs WHERE scope=?", (scope,))
        if keys:
            quota = FreeTierQuotaManager(
                self.root / "voice-control.sqlite3", self.config
            )
            try:
                for key in keys:
                    quota.release(key)
            finally:
                quota.close()
        self.store.forget("voice_context", self.owner(), chat)

    def allowed(self, message, now):
        owner = self.owner()
        chat = message["chat"]["id"]
        sender = message["from"]["id"]
        cid = message["business_connection_id"]
        stamp = message["date"]
        if (
            not self.store.archive.access.allowed(owner, chat)
            or self.store.get("conn", cid) is not True
            or not self.store.get("memory_enabled", owner, chat)
        ):
            return False
        policy = self.store.archive.policy(owner, chat)
        if (
            policy.get("cid") != cid
            or not max(
                policy.get("since", now + 1),
                self.store.get("memory_enabled", owner, chat),
            )
            <= stamp
            <= now
        ):
            return False
        permit = self.store.get("voice_owner", owner, chat)
        if (
            not isinstance(permit, dict)
            or permit.get("cid") != cid
            or not permit.get("at", now + 1) < stamp < permit["at"] + 30 * 86400
            or now >= permit["at"] + 30 * 86400
        ):
            return False
        if sender == owner:
            return True
        if sender != chat:
            return False
        peer = self.store.get("voice_peer", owner, chat)
        return (
            isinstance(peer, dict)
            and peer.get("cid") == cid
            and peer.get("mid", 0) < message["message_id"]
            and peer.get("at", now + 1) <= stamp < peer["at"] + 30 * 86400
            and now < peer["at"] + 30 * 86400
        )

    def observe(self, owner, kind, message, now):
        if self.owner() != owner:
            return
        chat = (message.get("chat") or {}).get("id")
        cid = message.get("business_connection_id")
        sender = (message.get("from") or {}).get("id")
        if type(chat) is not int or not cid:
            return
        if kind == "deleted_business_messages":
            for mid in message.get("message_ids", []):
                self.store.db.execute(
                    "DELETE FROM jv_jobs WHERE id=?",
                    (self.store.index(("voice", owner, cid, chat, mid)),),
                )
            return
        if kind != "business_message":
            return
        if (
            type(message.get("date")) is not int
            or type(message.get("message_id")) is not int
            or message["message_id"] <= 0
            or not 0 < message["date"] <= now
        ):
            return
        text = message.get("text")
        text = text.strip()[:1200] if isinstance(text, str) else ""
        if (
            sender == chat
            and not (message.get("from") or {}).get("is_bot")
            and not message.get("sender_business_bot")
            and not self.store.memory.restricted(message)
        ):
            if text == "/voice_revoke":
                self.store.forget("voice_peer", owner, chat)
                self.cancel(chat)
                self.store.say(
                    owner,
                    "Собеседник отозвал передачу речи в Groq. Ожидающие задания удалены.",
                )
                return
            if text == "/voice_allow" and self.store.archive.access.allowed(
                owner, chat
            ):
                self.store.put(
                    {"cid": cid, "at": message["date"], "mid": message["message_id"]},
                    "voice_peer",
                    owner,
                    chat,
                )
                self.store.say(
                    owner,
                    "Согласие собеседника на Groq зарегистрировано на 30 дней. Отзыв: /voice_revoke в исходном диалоге.",
                )
                return
        if text and not text.startswith("/"):
            if self.store.db.execute(
                "SELECT 1 FROM jv_jobs WHERE scope=? AND state IN ('PENDING','PROCESSING','WAITING_FOR_QUOTA') LIMIT 1",
                (self.store.archive.scope(owner, chat),),
            ).fetchone():
                values = self.store.get("voice_context", owner, chat) or []
                minimal = {
                    k: message[k]
                    for k in (
                        "message_id",
                        "date",
                        "chat",
                        "from",
                        "business_connection_id",
                        "text",
                    )
                    if k in message
                }
                values = [
                    v
                    for v in values
                    if v["date"] > now - 3600
                    and v["message_id"] != message["message_id"]
                ]
                self.store.put(
                    [*values, minimal][-6:],
                    "voice_context",
                    owner,
                    chat,
                    expires_at=int(now) + 3600,
                )
        voice = message.get("voice")
        if (
            not isinstance(voice, dict)
            or not voice.get("file_id")
            or self.store.memory.restricted(message)
        ):
            return
        import os

        if self.config.unavailable(
            os.environ.get("GROQ_API_KEY", ""), now
        ) or not self.allowed(message, now):
            return
        duration = voice.get("duration")
        size = voice.get("file_size")
        if (
            type(duration) is not int
            or not 0 < duration <= self.config.max_duration
            or type(size) is not int
            or not 0 < size <= self.config.max_file_size
        ):
            return
        key = self.store.index(("voice", owner, cid, chat, message["message_id"]))
        if self.store.db.execute("SELECT 1 FROM jv_jobs WHERE id=?", (key,)).fetchone():
            return
        if (
            self.store.db.execute(
                "SELECT count(*) FROM jv_jobs WHERE state IN ('PENDING','PROCESSING','WAITING_FOR_QUOTA','TRANSCRIBED')"
            ).fetchone()[0]
            >= self.config.profile_queue
        ):
            return
        policy = self.store.archive.policy(owner, chat)
        expires = min(
            now + self.config.job_ttl, message["date"] + policy["days"] * 86400
        )
        quota = FreeTierQuotaManager(self.root / "voice-control.sqlite3", self.config)
        try:
            if not quota.slot(key, expires, now):
                return
        finally:
            quota.close()
        data = {
            "message": {
                k: message[k]
                for k in (
                    "message_id",
                    "date",
                    "chat",
                    "from",
                    "business_connection_id",
                )
            },
            "file_id": voice["file_id"],
            "duration": duration,
            "attempts": 0,
            "enqueued_at": now,
        }
        self.store.db.execute(
            "INSERT OR REPLACE INTO jv_privacy VALUES (?,?)",
            (
                self.store.index(("memory_enabled", owner, chat)),
                self.store.archive.scope(owner, chat),
            ),
        )
        self.store.db.execute(
            "INSERT OR IGNORE INTO jv_jobs VALUES (?,?,?,?,?,?,0)",
            (
                key,
                self.store.archive.scope(owner, chat),
                self.store.pack(data),
                "PENDING",
                now,
                expires,
            ),
        )

    def claim(self, now):
        self.store.db.execute("DELETE FROM jv_jobs WHERE expires<=?", (now,))
        row = self.store.db.execute(
            "SELECT id,data,expires FROM jv_jobs WHERE due<=? AND (state IN ('PENDING','WAITING_FOR_QUOTA') OR state='PROCESSING' AND lease<=?) ORDER BY due,id LIMIT 1",
            (now, now),
        ).fetchone()
        if not row:
            return None
        key, blob, expires = row
        data = self.store.unpack(blob)
        if data.get("attempts", 0) >= 3:
            self.finish(key, "FAILED")
            return None
        if not self.allowed(data["message"], now):
            self.finish(key, "RESTRICTED")
            return None
        data["attempts"] += 1
        data["lease_id"] = secrets.token_hex(8)
        self.store.db.execute(
            "UPDATE jv_jobs SET state='PROCESSING',lease=?,data=? WHERE id=?",
            (now + 180, self.store.pack(data), key),
        )
        return key, data, expires

    def valid(self, key, data, now):
        row = self.store.db.execute(
            "SELECT data,state,expires FROM jv_jobs WHERE id=?", (key,)
        ).fetchone()
        return bool(
            row
            and row[1] == "PROCESSING"
            and row[2] > now
            and self.store.unpack(row[0]).get("lease_id") == data.get("lease_id")
            and self.allowed(data["message"], now)
        )

    def finish(self, key, state, reason=""):
        self.store.db.execute(
            "UPDATE jv_jobs SET state=?,data=?,lease=0 WHERE id=?",
            (state, self.store.pack({"reason": reason}), key),
        )

    def defer(self, key, data, due):
        self.store.db.execute(
            "UPDATE jv_jobs SET state='WAITING_FOR_QUOTA',due=?,data=?,lease=0 WHERE id=?",
            (due, self.store.pack(data), key),
        )

    def complete(self, key, data, text, quality, now):
        if not self.valid(key, data, now):
            self.finish(key, "RESTRICTED")
            return False
        m = {
            **data["message"],
            "text": text,
            "source_type": "voice",
            "audio_duration": data["duration"],
            "asr_provider": "groq",
            "asr_model": self.config.model,
            "transcript_status": quality,
        }
        if quality != "GOOD":
            m["_journal_needs_confirmation"] = True
        policy = self.store.archive.policy(self.owner(), m["chat"]["id"])
        self.store.memory.observe(self.owner(), m, policy, int(now))
        # Replay only bounded later fragments, using original IDs/timestamps; existing tasks deduplicate.
        for later in sorted(
            self.store.get("voice_context", self.owner(), m["chat"]["id"]) or [],
            key=lambda v: (v["date"], v["message_id"]),
        ):
            if (
                (later["date"], later["message_id"]) > (m["date"], m["message_id"])
                and later["business_connection_id"] == m["business_connection_id"]
                and not later["text"].startswith("/")
            ):
                self.store.memory.observe(self.owner(), later, policy, int(now))
        self.finish(key, "COMPLETED")
        if not self.store.db.execute(
            "SELECT 1 FROM jv_jobs WHERE scope=? AND state IN ('PENDING','PROCESSING','WAITING_FOR_QUOTA') LIMIT 1",
            (self.store.archive.scope(self.owner(), m["chat"]["id"]),),
        ).fetchone():
            self.store.forget("voice_context", self.owner(), m["chat"]["id"])
        return True
