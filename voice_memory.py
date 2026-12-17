"""Per-profile encrypted voice admission and durable jobs; shared existing Memory only."""

import secrets
import time
from voice_asr import VoiceConfig, FreeTierQuotaManager, MAX_ATTEMPTS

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
        if text.split()[:1] != ["/voice_status"]:
            return False
        import os
        from voice_availability import (
            AUTH_FAILED, MODEL_UNAVAILABLE, PROVIDER_UNAVAILABLE, QUOTA_EXHAUSTED,
            RATE_LIMITED, format_timestamp_utc, operator_action, operator_explanation,
            public_availability,
        )

        av = self.config.availability(os.environ.get("GROQ_API_KEY", ""), time.time())
        provider = getattr(self, "provider_state", None)
        if av.ready and provider:
            # Runtime failure latch (auth/rate/provider) overrides static READY.
            provider_states = {
                "CREDENTIALS": (AUTH_FAILED, "Голосовой контур временно недоступен. Причина: ошибка авторизации Groq API.",
                                "Проверьте действующий ключ Groq API в защищённом voice.env; не отправляйте ключ в чат."),
                "QUOTA": (RATE_LIMITED, "Обработка голосовых временно ограничена лимитом провайдера.",
                          "Повторные попытки ограничены; основные функции Journal продолжают работать."),
                "TEMPORARY": (PROVIDER_UNAVAILABLE, "Голосовой контур временно недоступен. Причина: провайдер распознавания временно не отвечает.",
                              "Основные функции работают; голосовые восстановятся автоматически после паузы."),
                "MODEL_UNAVAILABLE": (MODEL_UNAVAILABLE, "Голосовой контур временно недоступен. Причина: выбранная модель распознавания недоступна.",
                                      "Проверьте доступность whisper-large-v3-turbo в консоли Groq."),
            }
            state, explanation, action = provider_states.get(
                str(provider),
                (RATE_LIMITED, "Голосовой контур временно недоступен из-за состояния провайдера.",
                 "Основные функции Journal продолжают работать."),
            )
            status_block = explanation + "\nДействие: " + action
        else:
            status_block = operator_explanation(av)
            if not av.ready:
                status_block += "\nДействие: " + operator_action(av)
        counts = dict(
            self.store.db.execute("SELECT state,count(*) FROM jv_jobs GROUP BY state")
        )
        claims = ", ".join(k + ": " + str(v) for k, v in sorted(counts.items())) or "нет"
        details = []
        if av.verified_at:
            details.append(
                "Подтверждение условий Groq зарегистрировано: "
                + format_timestamp_utc(av.verified_at)
                + "; срок действия не ограничен, повторное подтверждение — при изменении настроек или условий провайдера."
            )
        local = self.store.memory.diagnostics(owner) if getattr(self.store, "memory", None) else {}
        accepted = sum(v for k, v in local.items() if k.startswith("voice_enqueued"))
        rejected = sum(v for k, v in local.items() if k.startswith("voice_rejected"))
        if accepted or rejected:
            details.append(f"Принято в этом профиле: {accepted}; отклонено: {rejected}.")
        self.store.say(
            owner,
            "Голосовые · Groq / " + self.config.model + "\n"
            + status_block + "\n"
            + ("\n".join(details) + "\n" if details else "")
            + "Ваши задания: " + claims + "\n"
            + "Memory и голосовые обрабатываются автоматически только в доступных диалогах. "
              "Причина недоступности и срок подтверждения видны в этом сообщении и в /runtime_status. "
              "Прекратить обработку чата: /archive_delete ID или убрать доступ бота в Telegram."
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
        with self.store.db:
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
        with self.store.db:
            self.store.forget("voice_context", self.owner(), chat)

    def allowed(self, message, now):
        owner = self.owner()
        if not isinstance(message,dict):
            return False
        chat_value=message.get("chat")
        sender_value=message.get("from")
        if not isinstance(chat_value,dict) or not isinstance(sender_value,dict):
            return False
        chat=chat_value.get("id");sender=sender_value.get("id")
        cid=message.get("business_connection_id");stamp=message.get("date")
        if (type(owner) is not int or type(chat) is not int or type(sender) is not int
                or type(stamp) is not int or type(message.get("message_id")) is not int
                or message["message_id"]<=0 or not isinstance(cid,str) or not cid
                or sender_value.get("is_bot") or message.get("sender_business_bot")):
            return False
        if (
            not self.store.archive.access.allowed(owner, chat)
            or self.store.get("conn", cid) is not True
        ):
            return False
        policy = self.store.archive.policy(owner, chat)
        if policy.get("cid") != cid or not policy.get("since", now + 1) <= stamp <= now:
            return False
        # Voice is a permanent core feature: no per-dialog permit exists any more.
        # The remaining scope is the allowed dialog and a participant inside it.
        return sender in (owner, chat)

    def observe(self, owner, kind, message, now):
        if self.owner() != owner:
            return
        chat = (message.get("chat") or {}).get("id")
        cid = message.get("business_connection_id")
        if type(chat) is not int or not cid:
            return
        if kind == "deleted_business_messages":
            values=self.store.get('voice_context',owner,chat) or []
            deleted=set(message.get('message_ids',[]))
            values=[v for v in values if v['message_id'] not in deleted]
            if values:
                self.store.put(values,'voice_context',owner,chat,expires_at=max(v['date'] for v in values)+3600)
            else:self.store.forget('voice_context',owner,chat)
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
        if not isinstance(voice, dict) or not voice.get("file_id"):
            return
        if self.store.memory.restricted(message):
            self.store.memory.diag_increment(owner, "voice_rejected_privacy", 1, now)
            return
        boundary = self.store.get("voice_processing_epoch_2451", owner)
        if type(boundary) is not int:
            # Fresh profiles may receive their first live update a few seconds late.
            # The installer pins existing profiles to deployment time separately.
            boundary = min(int(now), message["date"])
            self.store.put(boundary, "voice_processing_epoch_2451", owner)
        if message["date"] < boundary:
            self.store.memory.diag_increment(owner, "voice_rejected_epoch", 1, now)
            return  # New live admission only; never sweep archived audio.
        import os

        av = self.config.availability(os.environ.get("GROQ_API_KEY", ""), now)
        if not av.ready:
            self.store.memory.diag_increment(owner, "voice_rejected_unavailable", 1, now)
            self.store.memory.diag_increment(
                owner, "voice_rejected_" + av.state.lower(), 1, now
            )
            return
        if not self.allowed(message, now):
            self.store.memory.diag_increment(owner, "voice_rejected_access", 1, now)
            return
        duration = voice.get("duration")
        size = voice.get("file_size")
        if (
            type(duration) is not int
            or not 0 < duration <= self.config.max_duration
            or (size is not None and (type(size) is not int
                                      or not 0 < size <= self.config.max_file_size))
        ):
            self.store.memory.diag_increment(owner, "voice_rejected_invalid_audio", 1, now)
            return
        key = self.store.index(("voice", owner, cid, chat, message["message_id"]))
        if self.store.db.execute("SELECT 1 FROM jv_jobs WHERE id=?", (key,)).fetchone():
            self.store.memory.diag_increment(owner, "voice_deduplicated", 1, now)
            return
        if (
            self.store.db.execute(
                "SELECT count(*) FROM jv_jobs WHERE state IN ('PENDING','PROCESSING','WAITING_FOR_QUOTA','TRANSCRIBED')"
            ).fetchone()[0]
            >= self.config.profile_queue
        ):
            self.store.memory.diag_increment(owner, "voice_rejected_queue_full", 1, now)
            return
        policy = self.store.archive.policy(owner, chat)
        expires = min(
            now + self.config.job_ttl, message["date"] + policy["days"] * 86400
        )
        quota = FreeTierQuotaManager(self.root / "voice-control.sqlite3", self.config)
        try:
            if not quota.slot(key, expires, now):
                self.store.memory.diag_increment(owner, "voice_rejected_global_queue", 1, now)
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
        self.store.memory.diag_increment(owner, "voice_enqueued", 1, now)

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
        if data.get("attempts", 0) >= MAX_ATTEMPTS:
            self.finish(key, "FAILED", "ATTEMPTS_EXHAUSTED")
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
            # A stale/restarted worker must not clobber a newer lease or a
            # task that is still being processed by another worker.
            row = self.store.db.execute(
                "SELECT data,state FROM jv_jobs WHERE id=?", (key,)
            ).fetchone()
            if row:
                try:
                    current = self.store.unpack(row[0])
                except Exception:
                    current = {}
                if current.get("lease_id") == data.get("lease_id"):
                    self.finish(key, "RESTRICTED")
            return False
        from voice_normalize import normalize_transcript
        normalized = normalize_transcript(text)
        m = {
            **data["message"],
            "text": normalized,
            "source_type": "voice",
            "audio_duration": data["duration"],
            "asr_provider": self.config.provider,
            "asr_model": self.config.model,
            "transcript_status": quality,
        }
        if quality != "GOOD":
            m["_journal_needs_confirmation"] = True
        policy = self.store.archive.policy(self.owner(), m["chat"]["id"])
        if getattr(self.store.search,'deep',False):
            # Durable Voice хранит аудио-ID отдельно от минимального message.
            # Вернём его только для сверки с текущим разрешённым источником.
            source_message={**m,'voice':{'file_id':data['file_id']}}
            self.store.search.index.record_transcript(self.owner(),source_message,text,quality,now,normalized=normalized)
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
