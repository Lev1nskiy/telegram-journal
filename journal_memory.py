"""Opt-in reminders from dated commitments in consented dialogs."""

import re
import secrets
import time
from datetime import datetime, timedelta, timezone

MOSCOW = timezone(timedelta(hours=3))
WEEKDAYS = {
    "понедельник": 0, "вторник": 1, "среду": 2, "четверг": 3,
    "пятницу": 4, "субботу": 5, "воскресенье": 6,
}
DAYS = {"сегодня": 0, "завтра": 1, "послезавтра": 2}
DAY_PATTERN = "|".join((*DAYS, *WEEKDAYS))
SCHEDULE = re.compile(
    rf"(?<![\w.])(?:(?:в\s+)?(?P<day>{DAY_PATTERN}|[0-9]{{1,2}}\.[0-9]{{1,2}}(?:\.[0-9]{{4}})?)"
    r"[ ,]+(?:в\s+)?(?P<clock>[0-9]{1,2}:[0-9]{2})(?![\w:])"
    r"|через\s+(?P<amount>[1-9][0-9]{0,2})\s+(?P<unit>минут[уы]?|мин|час(?:а|ов)?|ч)(?!\w))",
    re.IGNORECASE,
)
CLOCK_ONLY = re.compile(r"(?:в\s+)?([0-9]{1,2}:[0-9]{2})", re.IGNORECASE)
DAY_ONLY = re.compile(rf"(?<![\w.])(?:{DAY_PATTERN}|[0-9]{{1,2}}\.[0-9]{{1,2}}(?:\.[0-9]{{4}})?)(?![\w.])",
                      re.IGNORECASE)
EXPLICIT = re.compile(r"^напомни(?:\s+мне)?\b[\s,:-]*", re.IGNORECASE)
COMMITMENT = re.compile(
    r"\b(?:созвон(?:имся)?|созваниваемся|звонок|встреч[аиу]|встречаемся|встретимся|приду|приеду|"
    r"отправлю|скину|пришлю|сдам|заберу|оплачу|позвоню|зайду|подключусь|"
    r"надо|нужно|не\s+забыть|не\s+забудь|дедлайн|запис[ьи]|сдать|отправить|скинуть|позвонить|"
    r"отч[её]т|презентаци[яию]|собрани[ея]|совещани[ея]|сдача|оплата|экзамен|зач[её]т|"
    r"вылет|поезд|запуск|публикаци[яию]|подписать|проверить|загрузить|заехать|забрать)\b",
    re.IGNORECASE,
)
UNCERTAIN = re.compile(
    r"\b(?:может\s+быть|возможно|наверное|если|не\s+(?:смогу|буду|надо|нужно)|"
    r"не\s+(?:приду|приеду|скину|отправлю|позвоню|созвонимся|встретимся)|"
    r"отмена|отменяем|отменили|переносим)\b", re.IGNORECASE,
)
CONFIRMATION = re.compile(
    r"(?:да(?:[, ]+(?:давай|договорились|подтверждаю))?|давай|договорились|"
    r"подтверждаю|согласен|согласна|подходит|ок(?:ей)?)"
    r"(?:\s+по\s+(?P<topic>[\w -]{2,80}))?[.! ]*", re.IGNORECASE,
)
MAX_PENDING = 50
DEFAULT_CONTEXT = (200, 72)
MAX_CONTEXT = (5000, 720)
NEARBY_MESSAGES = 6
NEARBY_SECONDS = 3600


def topic_matches(topic, body):
    def words(value):
        return re.findall(r"[^\W_]+", value.casefold().replace("ё", "е"))

    terms = words(topic)
    candidates = words(body)
    return bool(terms) and all(
        any(word == candidate or len(word) >= 5 and candidate.startswith(word[:5])
            for candidate in candidates) for word in terms)


def parse_reminder(text, stamp, *, confirmed=False):
    text = text.strip()
    if not text or len(text) > 500 or UNCERTAIN.search(text) or ("?" in text and not confirmed):
        return None
    explicit = EXPLICIT.match(text)
    matches = list(SCHEDULE.finditer(text))
    if len(matches) != 1:
        return None
    match = matches[0]
    body = (text[explicit.end() if explicit else 0:match.start()] + " " + text[match.end():])
    body = re.sub(r"\s+", " ", body).strip(" \t\n,.:;!?–—-")
    if (not body or len(body) > 300 or re.search(r"\b[0-9]{1,2}:[0-9]{2}\b", body)
            or not (explicit or COMMITMENT.search(body))):
        return None
    try:
        source = datetime.fromtimestamp(stamp, MOSCOW)
        if match["amount"]:
            factor = 60 if match["unit"].lower().startswith("мин") else 3600
            return stamp + int(match["amount"]) * factor, body
        day = match["day"].lower()
        if day in DAYS:
            target = source.date() + timedelta(days=DAYS[day])
        elif day in WEEKDAYS:
            delta = (WEEKDAYS[day] - source.weekday()) % 7
            target = source.date() + timedelta(days=delta)
        else:
            if day.count(".") == 1:
                day += f".{source.year}"
            target = datetime.strptime(day, "%d.%m.%Y").date()
        clock = datetime.strptime(match["clock"], "%H:%M").time()
        due = datetime.combine(target, clock, MOSCOW)
        if day in WEEKDAYS and due <= source:
            due += timedelta(days=7)
        return int(due.timestamp()), body
    except (ValueError, OverflowError, OSError):
        return None


class LegacyMemory:
    def __init__(self, store, archive, format_time):
        self.store = store
        self.archive = archive
        self.format_time = format_time

    def pending(self, owner):
        return self.store.get("memory_pending", owner) or []

    def save(self, owner, reminders):
        if reminders:
            self.store.put(reminders, "memory_pending", owner,
                           expires_at=max(item["deadline"] for item in reminders))
        else:
            self.store.forget("memory_pending", owner)

    def disable(self, owner, chat):
        self.store.forget("memory_enabled", owner, chat)
        self.save(owner, [item for item in self.pending(owner) if item["chat"] != chat])

    def context_settings(self, owner, chat):
        value = self.store.get("memory_context", owner, chat) or DEFAULT_CONTEXT
        if isinstance(value, dict):value=(value.get('messages'),value.get('hours'))
        if (not isinstance(value,(list,tuple)) or len(value)!=2
                or any(type(n) is not int or not 1<=n<=bound for n,bound in zip(value,MAX_CONTEXT))):
            return DEFAULT_CONTEXT
        return tuple(value)

    def command(self, owner, text):
        parts = text.strip().split()
        if not parts:
            return False
        command = parts[0]
        if command == "/reminders" and len(parts) == 1:
            items = sorted(self.pending(owner), key=lambda item: item["due"])
            lines = [f"{self.format_time(item['due'])} · {item['body']} · /forget_{item['id']}"
                     for item in items if self.active(owner, item) and item["deadline"] > time.time()]
            self.store.say(owner, "Напоминания (МСК)\n" + "\n".join(lines) if lines else "Напоминаний пока нет.")
        elif len(parts) == 1 and re.fullmatch(r"/forget_[0-9a-f]{12}", command):
            items = self.pending(owner)
            remaining = [item for item in items if item["id"] != command[8:]]
            self.save(owner, remaining)
            self.store.say(owner, "Напоминание отменено." if len(remaining) < len(items) else "Напоминание не найдено.")
        elif command == "/memory_context":
            if (len(parts) not in (2, 4) or any(re.fullmatch(r"[1-9][0-9]{0,15}", part) is None
                                                for part in parts[1:])):
                self.store.say(owner, "Формат: /memory_context ID_чата [сообщения часы]")
                return True
            chat = int(parts[1])
            if self.archive.policy(owner, chat).get("mode") != "active":
                self.store.say(owner, "Для настройки окна нужен действующий архив чата.")
                return True
            if len(parts) == 4:
                count, hours = map(int, parts[2:])
                if not (1 <= count <= MAX_CONTEXT[0] and 1 <= hours <= MAX_CONTEXT[1]):
                    self.store.say(owner, "Допустимо от 1 до 5000 сообщений и от 1 до 720 часов.")
                    return True
                self.store.put([count, hours], "memory_context", owner, chat)
            count, hours = self.context_settings(owner, chat)
            self.store.say(owner, f"Окно Memory · до {count} сообщений за {hours} ч.")
        elif command in ("/memory_on", "/memory_off"):
            if len(parts) != 2 or re.fullmatch(r"[1-9][0-9]{0,15}", parts[1]) is None:
                self.store.say(owner, f"Формат: {command} ID_чата")
                return True
            chat = int(parts[1])
            policy = self.archive.policy(owner, chat)
            if command == "/memory_off":
                self.store.put(True, 'memory_optout', owner, chat)
                self.disable(owner, chat)
                self.store.say(owner, "Memory выключен. Ожидающие напоминания этого диалога отменены.")
            elif policy.get("mode") == "active" and self.store.get("conn", policy["cid"]) is True:
                self.store.forget('memory_optout', owner, chat)
                if not self.store.get("memory_enabled", owner, chat):
                    self.store.put(int(time.time()), "memory_enabled", owner, chat)
                self.store.say(owner, "Memory включён. Задачи: /tasks, напоминания: /reminders. "
                               "Время московское. Список: /reminders. Окно: /memory_context ID_чата.")
            else:
                self.store.say(owner, "Для Memory нужен доступный архив диалога и подключение Telegram.")
        else:
            return False
        return True

    def active(self, owner, item):
        chat = item["chat"]
        policy = self.archive.policy(owner, chat)
        return (bool(self.store.get("memory_enabled", owner, chat))
                and policy.get("mode") == "active" and policy.get("cid") == item["cid"]
                and self.store.get("conn", item["cid"]) is True)

    def observe(self, owner, message, policy, now):
        chat = message["chat"]["id"]
        enabled = self.store.get("memory_enabled", owner, chat)
        sender = message.get("from") or {}
        stamp, mid = message.get("date"), message.get("message_id")
        if (not enabled or sender.get("id") != owner or self.restricted(message)
                or type(stamp) is not int or type(mid) is not int or mid <= 0
                or not max(enabled, policy["since"]) <= stamp <= now
                or not isinstance(message.get("text"), str)):
            return
        cid = message["business_connection_id"]
        source = message
        confirmed = CONFIRMATION.fullmatch(message["text"].strip())
        parsed = None
        related_mid = None
        deadline = stamp + policy["days"] * 86400
        if confirmed:
            reply = message.get("reply_to_message")
            if reply is not None:
                if not isinstance(reply, dict) or not self.valid_reply(reply, chat, cid, policy, enabled, stamp):
                    return
                source = reply
                deadline = source["date"] + policy["days"] * 86400
            else:
                result = self.resolve_context(owner, chat, cid, policy, message, now, confirmed["topic"])
                if result is None:
                    return
                source, related_mid, parsed, deadline = result
        source_stamp, source_mid = source["date"], source["message_id"]
        key = ("memory_seen", owner, cid, chat, source_mid)
        if self.store.get(*key):
            return
        if parsed is None:
            parsed = parse_reminder(source["text"], source_stamp, confirmed=bool(confirmed))
        if parsed is None:
            return
        due, body = parsed
        if not now < due < deadline:
            return
        reminders = self.pending(owner)
        if len(reminders) >= MAX_PENDING:
            return
        item = {"id": secrets.token_hex(6), "chat": chat, "cid": cid, "mid": mid, "source_mid": source_mid,
                "related_mid": related_mid,
                "body": body, "due": due, "deadline": deadline}
        self.save(owner, [*reminders, item])
        self.store.put(True, *key, expires_at=due + 86400)
        boundary = self.archive.queue_boundary()
        self.store.say(owner, f"⏰ Напоминание на {self.format_time(due)} МСК\n{body}\n"
                       f"Отменить: /forget_{item['id']}")
        self.archive.tag(boundary, self.archive.scope(owner, chat), min(due, deadline))

    def resolve_context(self, owner, chat, cid, policy, message, now, topic):
        count, hours = self.context_settings(owner, chat)
        stamp = message["date"]
        since = max(policy["since"], stamp - (hours * 3600 if topic else min(hours * 3600, NEARBY_SECONDS)))
        if not topic:
            count = min(count, NEARBY_MESSAGES)
        identity = self.store.index(("ja_message", owner, cid, chat, message["message_id"]))
        current = self.archive.select(identity)
        if not current or current[4]:
            return None
        rows = self.store.db.execute("""
            SELECT v.data, v.availability, m.retain_until
            FROM ja_messages AS m LEFT JOIN ja_versions AS v ON v.id=m.latest
            WHERE m.scope=? AND m.retain_until>? AND m.sent_sort>=?
                AND (m.sent_sort,m.id)<(?,?) AND m.deleted=0
            ORDER BY m.sent_sort DESC,m.id DESC LIMIT ?
        """, (self.archive.scope(owner, chat), now, since, stamp, current[0], count))
        contexts = []
        for packed, availability, deadline in rows:
            if not packed or availability == "restricted":
                continue
            data = self.store.unpack(packed)
            text = data.get("message_text")
            if (data["business_connection_id"] != cid or data["chat_id"] != chat
                    or data["sender_id"] not in (owner, chat) or not isinstance(text, str) or not text.strip()
                    or data["message_type"] != "text"):
                continue
            contexts.append(({"date": data["edited_at"] or data["sent_at"],
                              "message_id": data["message_id"], "text": text, "sender_id": data["sender_id"]}, deadline))
        from journal_nlp import classify_rules
        def personal(source):
            decision=classify_rules(source['text'],'owner' if source['sender_id']==owner else 'peer',confirmed=True)
            return decision.assignee!='peer' and decision.intent not in ('negation','third_party','quote_or_hypothetical','delegation')
        candidates = {}
        for index, (source, deadline) in enumerate(contexts):
            source_text = source["text"].strip()
            if source["date"] > stamp:
                continue
            if UNCERTAIN.search(source_text):
                if not candidates and (not topic or topic_matches(topic, source_text)):
                    return None
                continue
            parsed = parse_reminder(source_text, source["date"], confirmed=True)
            if parsed and not personal(source):continue
            related_mid = None
            fragment = source_text.strip(" .!?")
            clock_only = CLOCK_ONLY.fullmatch(fragment)
            if parsed is None and (SCHEDULE.fullmatch(fragment) or clock_only):
                for task, task_deadline in contexts[index + 1:index + NEARBY_MESSAGES]:
                    if not 0 <= source["date"] - task["date"] <= NEARBY_SECONDS:
                        break
                    task_text = task["text"].strip()
                    if UNCERTAIN.search(task_text) or SCHEDULE.search(task_text):
                        break
                    if COMMITMENT.search(task_text):
                        if not personal(task):break
                        if clock_only:
                            days = list(DAY_ONLY.finditer(task_text))
                            if len(days) != 1:
                                break
                            day = days[0]
                            combined = task_text[:day.end()] + " в " + clock_only[1] + task_text[day.end():]
                            parsed = parse_reminder(combined, task["date"], confirmed=True)
                        else:
                            parsed = parse_reminder(fragment + " " + task_text, source["date"], confirmed=True)
                        related_mid = task["message_id"]
                        deadline = min(deadline, task_deadline)
                        break
            if parsed and now < parsed[0] < deadline and (not topic or topic_matches(topic, parsed[1])):
                candidates.setdefault((parsed[0], parsed[1].casefold()), (source, related_mid, parsed, deadline))
                if len(candidates) > 1:
                    return None
        return next(iter(candidates.values()), None)

    @staticmethod
    def restricted(message):
        return (bool((message.get("from") or {}).get("is_bot") or message.get("sender_business_bot")
                     or message.get("has_protected_content") or (message.get("chat") or {}).get("has_protected_content"))
                or any(field in message for field in (
                    "paid_media", "forward_origin", "ttl_seconds", "is_ephemeral",
                    "self_destruct_type", "ephemeral_message_id")))

    def valid_reply(self, source, chat, cid, policy, enabled, stamp):
        source_chat = source.get("chat") or {}
        date, mid = source.get("date"), source.get("message_id")
        if (self.restricted(source) or source_chat.get('id')!=chat
                or source.get('business_connection_id',cid)!=cid):return False
        from journal_nlp import classify_rules
        decision = classify_rules(source.get('text') or '', 'peer', confirmed=True)
        return (decision.assignee != 'peer' and decision.intent not in ('negation', 'third_party', 'quote_or_hypothetical')
                and source_chat.get("id") == chat and source_chat.get("type") == "private"
                and (source.get("from") or {}).get("id") == chat
                and source.get("business_connection_id", cid) == cid
                and not self.restricted(source) and isinstance(source.get("text"), str)
                and type(date) is int and max(enabled, policy["since"]) <= date <= stamp
                and type(mid) is int and mid > 0)

    def remove_sources(self, owner, chat, cid, message_ids):
        items = self.pending(owner)
        remaining = [item for item in items if not (
            item["chat"] == chat and item["cid"] == cid
            and any(item.get(key) in message_ids for key in ("mid", "source_mid", "related_mid")))]
        if len(remaining) != len(items):
            self.save(owner, remaining)

    def step(self, now):
        owner = self.store.get("owner")
        if not owner:
            return 25
        items = self.pending(owner)
        remaining = []
        with self.store.db:
            for item in items:
                if item["deadline"] <= now or not self.active(owner, item):
                    continue
                if item["due"] > now:
                    remaining.append(item)
                    continue
                boundary = self.archive.queue_boundary()
                self.store.say(owner, "⏰ Напоминание\n" + item["body"])
                self.archive.tag(boundary, self.archive.scope(owner, item["chat"]), item["deadline"])
            if len(remaining) != len(items):
                self.save(owner, remaining)
        return min((item["due"] - now for item in remaining), default=25)


from memory_tasks import TaskMemoryMixin

class JournalMemory(TaskMemoryMixin, LegacyMemory):
    def __init__(self, store, archive, format_time):
        super().__init__(store, archive, format_time)
        self.init_tasks()

    def command(self, owner, text):
        if self.task_command(owner, text):
            return True
        return super().command(owner, text)
