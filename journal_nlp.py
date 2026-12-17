"""Local bounded morphology, intent/assignee decisions and explicit temporal semantics."""

from dataclasses import dataclass, asdict
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from functools import lru_cache
import calendar
import re
import threading
import time

VERSION = "memory-nlp-2"
MORPH_LOCK = threading.RLock()
_ANALYZER = None
SLANG = {
    "пж": "пожалуйста",
    "плз": "пожалуйста",
    "плиз": "пожалуйста",
    "скинь": "отправь",
    "закинь": "отправь",
    "отпиши": "напиши",
    "глянь": "посмотри",
    "чекни": "проверь",
    "репу": "репозиторий",
    "доки": "документы",
    "го": "давай",
    "позвани": "позвони",
    "презу": "презентацию",
    "пжлст": "пожалуйста",
    "заедь": "заезжай",
}
FILLERS = {"блять", "бля", "блин", "пожалуйста", "плиз", "пж", "плз"}
CONVERSATIONAL = re.compile(
    r"^(?:представь(?: себе)?|скажи честно|смотри какой|смотри как|живи и радуйся|иди нахуй|пошел нахуй|давай не будем)(?:\W|$)",
    re.I,
)
CANCEL = re.compile(
    r"\b(?:отбой|отмена|отменяем|отменили|(?<!не )отмени(?:те)?(?:\s+(?:задачу|напоминание|это))?|забей|не нужно|не надо|ничего делать не нужно)\b",
    re.I,
)
DONE = re.compile(
    r"\b(?:готово|сделано|выполнено|уже (?:отправил|оплатил|забрали|сделал|купил)|задача выполнена)\b",
    re.I,
)
MOVE = re.compile(r"\b(?:перенос|перенеси(?:те)?|переносим|перенесем|лучше|хотя нет|вместо)\b", re.I)
CONFIRM = re.compile(
    r"^(?:да(?:(?:\s*[,!]\s*)?(?:давай|договорились|хорошо|подтверждаю)\b|[.!]|$)"
    r"|(?:хорошо|ок(?:ей)?|ладно|соглас(?:ен|на)|подтверждаю|договорились|подходит|сделаю)"
    r"(?:\s+по\s+[а-яёa-z0-9 -]+)?(?:[.!]|$))",
    re.I,
)
INDIRECT_REQUEST = re.compile(
    r"\b(?:(?:мне|нам)\s+)?(?:(?:нужно|надо|необходимо|важно)|я\s+(?:прошу|поручаю))\s*,?\s+чтобы\s+(?:ты|вы)\s+(.+)"
)
# Situational subordinate clauses such as «как освободишься, ...»,
# «как будет минутка, ...» or «..., когда будешь свободен» describe timing,
# not an information question.  They are stripped for intent rules and removed
# from the compact action body.
TEMPORAL_SUBORDINATE = re.compile(
    r"(?:(?:^|[,;:—–-]\s*)\b(?:как|когда)\s+(?:сможешь|сможете|освободишься|освободитесь|"
    r"будет\s+(?:минутка|время|возможность)|получится|будешь\s+свободен|будешь\s+свободна|"
    r"будете\s+свободны|верн[её]шься|верн[её]тесь|закончишь|доедешь|приедешь|выйдешь|успеешь|"
    r"появится\s+(?:время|минутка|возможность))\b[^,.;!?]*(?:[,.;!?]|$))",
    re.I,
)


_ASK_ONLY_WORDS = {
    "скажи", "скажите", "подскажи", "подскажите", "узнай", "узнайте",
    "спроси", "спросите", "поинтересуйся", "интересно", "знаю", "не",
}


def strip_temporal_subordinate(text):
    """Remove bounded timing clauses; keep question-only/empty text intact."""
    if not isinstance(text, str):
        return text
    cleaned = TEMPORAL_SUBORDINATE.sub(" ", text)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,;:—–-")
    remaining_words = re.findall(r"[а-яёa-z0-9]+", cleaned, re.I)
    if not remaining_words or all(w in _ASK_ONLY_WORDS for w in remaining_words):
        return text
    return cleaned
NUMBERS = {
    "один": 1,
    "одну": 1,
    "одного": 1,
    "одной": 1,
    "два": 2,
    "две": 2,
    "двух": 2,
    "три": 3,
    "трех": 3,
    "четыре": 4,
    "четырех": 4,
    "пять": 5,
    "пяти": 5,
    "шесть": 6,
    "шести": 6,
    "семь": 7,
    "семи": 7,
    "восемь": 8,
    "восьми": 8,
    "девять": 9,
    "девяти": 9,
    "десять": 10,
    "десяти": 10,
    "одиннадцать": 11,
    "двенадцать": 12,
    "двенадцати": 12,
    "пятнадцать": 15,
    "двадцать": 20,
    "тридцать": 30,
    "сорок": 40,
}
# Spoken Russian cardinal/genitive/dative forms; composite numbers are parsed as one span.
NUMBERS.update(
    {
        "ноль": 0,
        "одному": 1,
        "двум": 2,
        "трем": 3,
        "четырем": 4,
        "тринадцать": 13,
        "тринадцати": 13,
        "четырнадцать": 14,
        "четырнадцати": 14,
        "пятнадцати": 15,
        "шестнадцать": 16,
        "шестнадцати": 16,
        "семнадцать": 17,
        "семнадцати": 17,
        "восемнадцать": 18,
        "восемнадцати": 18,
        "девятнадцать": 19,
        "девятнадцати": 19,
        "двадцати": 20,
        "тридцати": 30,
        "сорока": 40,
        "пятьдесят": 50,
        "пятидесяти": 50,
        "шестьдесят": 60,
        "шестидесяти": 60,
    }
)
for _ten, _value in (
    ("двадцать", 20),
    ("двадцати", 20),
    ("тридцать", 30),
    ("тридцати", 30),
    ("сорок", 40),
    ("сорока", 40),
    ("пятьдесят", 50),
    ("пятидесяти", 50),
):
    for _unit, _n in list(NUMBERS.items()):
        if 1 <= _n <= 9:
            NUMBERS[_ten + " " + _unit] = _value + _n

WEEKDAYS = {
    "понедельник": 0,
    "понедельника": 0,
    "понедельнику": 0,
    "вторник": 1,
    "вторника": 1,
    "вторнику": 1,
    "среду": 2,
    "среды": 2,
    "среде": 2,
    "четверг": 3,
    "четверга": 3,
    "четвергу": 3,
    "пятницу": 4,
    "пятницы": 4,
    "пятнице": 4,
    "субботу": 5,
    "субботы": 5,
    "субботе": 5,
    "воскресенье": 6,
    "воскресенья": 6,
    "воскресенью": 6,
}
MONTHS = {
    m: i + 1
    for i, m in enumerate(
        (
            "января",
            "февраля",
            "марта",
            "апреля",
            "мая",
            "июня",
            "июля",
            "августа",
            "сентября",
            "октября",
            "ноября",
            "декабря",
        )
    )
}


def normalize(text):
    text = re.sub(r"\s+", " ", text[:2000]).strip().casefold().replace("ё", "е")
    return re.sub(r"[а-яa-z]+", lambda m: SLANG.get(m[0], m[0]), text)


def warmup():
    global _ANALYZER
    with MORPH_LOCK:
        if _ANALYZER is None:
            import pymorphy3

            _ANALYZER = pymorphy3.MorphAnalyzer()
    return _ANALYZER


@lru_cache(maxsize=4096)
def morphology(word):
    # Only individual bounded tokens, never full private messages, are cached.
    if len(word) > 48:
        return ()
    with MORPH_LOCK:
        return tuple(
            (
                p.normal_form,
                p.tag.POS,
                p.tag.mood,
                p.tag.person,
                p.tag.number,
                p.tag.tense,
                p.score,
            )
            for p in warmup().parse(word)[:12]
        )


@lru_cache(maxsize=4096)
def nominal_cases(word, number=None, minimum=0.15):
    """Bounded grammatical readings of an argument next to a predicate."""
    with MORPH_LOCK:
        return frozenset(
            p.tag.case
            for p in warmup().parse(word)[:12]
            if p.tag.POS in ("NOUN", "NPRO")
            and (number is None or p.tag.number in (number, None))
            and p.score >= minimum
        )


def contextual_analysis(word, previous=None):
    """Resolve a noun/verb ambiguity only at a plausible predicate position."""
    variants=morphology(word)
    if not variants:return None
    best=variants[0]
    if best[1] not in ("NOUN","ADJF"):return best
    if isinstance(previous,str) and previous.isdigit():previous=None
    if previous not in (None,"я","мы","ты","вы","не","завтра","сегодня","послезавтра",
                        "вечером","утром","днем","ночью","сейчас","потом","затем",
                        "точно","обязательно","ну"):
        return best
    return next((p for p in variants if p[1]=="VERB" and (p[2]=="impr" or p[5]=="futr") and p[-1]>=0.05),best)


@dataclass
class Temporal:
    due: int | None = None
    end: int | None = None
    precision: str = "none"
    expression: str = ""
    label: str = "не указан"


def temporal(text, stamp, zone="Europe/Moscow"):
    from dataclasses import replace
    from russian_time import rewrite
    original = text if isinstance(text, str) else ""
    normalized = normalize(original)
    conditional = re.search(
        r"\b(?:если|при условии|как получится|если успею|если сможешь|"
        r"если будет возможность|если не против|если выйдет|если получится)\b",
        normalized,
    )
    if conditional and re.search(
        r"\b(?:сегодня|завтра|послезавтра|через|утр\w*|вечер\w*|днем|дня|ночи|"
        r"понедельник\w*|вторник\w*|сред[уы]|четверг\w*|пятниц\w*|суббот\w*|"
        r"воскресень\w*|недел\w*|месяц\w*|час\w*|минут\w*|\d{1,2}:\d{2})\b",
        normalized,
    ):
        return Temporal(
            precision="conditional",
            expression=conditional[0],
            label="Условный срок — уточни дату и время",
        )
    value = rewrite(normalized, stamp=stamp, zone=zone)
    if value.reason:
        return Temporal(precision=value.reason, expression='  '.join(value.expressions),
                        label='Уточни время: ' + ', '.join(value.expressions))
    result = _temporal(value.text, stamp, zone)
    if value.approximate and result.due is not None:
        result=replace(result,precision='approximate',label=result.label+' (примерно)')
    if value.expressions:
        result = replace(result, expression='  '.join(value.expressions))
    return result


def _temporal(text, stamp, zone="Europe/Moscow"):
    """Approximate clock windows are explicit product defaults, never exact claims."""
    t = normalize(text)
    now = datetime.fromtimestamp(stamp, ZoneInfo(zone))
    hits = []
    period_days = 0
    next_week = "на следующей неделе" in t
    number = r"(?:\d{1,3}|" + "|".join(sorted(NUMBERS, key=len, reverse=True)) + ")"
    within = re.search(
        r"\bв течение\s+(получаса|часа|дня|недели|"
        + number
        + r"\s+(?:минут\w*|мин|час\w*|ч|дн\w*|день|недел\w*))",
        t,
    )
    if within:
        v = within[1]
        if v in ("получаса", "часа", "дня", "недели"):
            delta = {"получаса": 1800, "часа": 3600, "дня": 86400, "недели": 604800}[v]
        else:
            amount, unit = v.rsplit(maxsplit=1)
            n = int(amount) if amount.isdigit() else NUMBERS[amount]
            delta = n * (60 if unit.startswith("мин") else 3600 if unit.startswith(("час", "ч"))
                         else 604800 if unit.startswith("недел") else 86400)
        return Temporal(
            int(stamp + delta), precision="approximate",
            expression=within[0], label=within[0] + " (примерно)",
        )
    relative = re.search(
        r"через\s+(полчаса|неделю|час|минуту|несколько дней|"
        + number
        + r"\s+(?:минут\w*|мин|час\w*|ч|дн\w*|день|недел\w*))",
        t,
    )
    if relative:
        v = relative[1]
        expr = relative[0]
        if v == "несколько дней":
            return Temporal(
                precision="unknown", expression=expr, label=expr + " — уточни срок"
            )
        if v in ("полчаса", "час", "минуту", "неделю"):
            delta = {"полчаса": 1800, "час": 3600, "минуту": 60, "неделю": 604800}[v]
        else:
            amount, unit = v.rsplit(maxsplit=1)
            n = int(amount) if amount.isdigit() else NUMBERS[amount]
            delta = n * (
                60
                if unit.startswith("мин")
                else 3600
                if unit.startswith(("час", "ч"))
                else 604800
                if unit.startswith("недел")
                else 86400
            )
        if delta <= 0:
            return Temporal(
                precision="invalid", expression=expr, label="Некорректный интервал"
            )
        if not re.search(r"дн|день|недел", v) or not re.search(
            r"утром|вечером|днем", t
        ):
            return Temporal(
                int(stamp + delta), precision="exact", expression=expr, label=expr
            )
        target = (now + timedelta(seconds=delta)).date()
        hits.append(expr)
    else:
        target = now.date()
    for word, offset in (("послезавтра", 2), ("завтра", 1), ("сегодня", 0)):
        if re.search(r"\b" + word + r"\b", t):
            target = now.date() + timedelta(days=offset)
            hits.append(word)
            break
    weekday = re.search(r"\b(?:" + "|".join(WEEKDAYS) + r")\b", t)
    if weekday:
        days = (WEEKDAYS[weekday[0]] - now.weekday()) % 7
        if next_week:
            days = 7 - now.weekday() + WEEKDAYS[weekday[0]]
        elif "следующ" in t:
            days = days or 7
        target = now.date() + timedelta(days=days)
        hits.append(weekday[0])
    date = re.search(r"\b(\d{1,2})\.(\d{1,2})(?:\.(\d{4}))?\b", t)
    named = re.search(r"\b(\d{1,2})\s+(" + "|".join(MONTHS) + r")\b", t)
    try:
        if date or named:
            day = int((date or named)[1])
            month = int(date[2]) if date else MONTHS[named[2]]
            year = int(date[3]) if date and date[3] else now.year
            target = now.date().replace(year=year, month=month, day=day)
            if target < now.date() and not (date and date[3]):
                target = target.replace(year=year + 1)
            hits.append((date or named)[0])
    except ValueError:
        return Temporal(precision="invalid", label="Некорректная дата")
    if "на выходных" in t and not hits:
        target = now.date() + timedelta(days=(5 - now.weekday()) % 7)
        period_days = 1
        hits.append("на выходных")
    if next_week and not hits:
        target = now.date() + timedelta(days=7 - now.weekday())
        period_days = 6
        hits.append("на следующей неделе")
    if "до конца месяца" in t:
        target = now.date().replace(day=calendar.monthrange(now.year, now.month)[1])
        hits.append("до конца месяца")
    if "в начале следующего месяца" in t:
        target = (now.date().replace(day=28) + timedelta(days=4)).replace(day=1)
        hits.append("в начале следующего месяца")
    end_week = re.search(r"\b(?:до|к) конца (?:этой )?недели\b", t)
    if end_week:
        target = now.date() + timedelta(days=(6 - now.weekday()) % 7)
        hits.append(end_week[0])
    calendar_day = bool(hits)
    # Explicit ranges («с 10:00 до 12:00», «между 14 и 16») must not be
    # rejected as two competing deadlines.
    range_match = re.search(
        r"\b(?:с|со|между)\s+([0-2]?\d(?::[0-5]\d)?|" + number + r")"
        r"(?:\s+(утра|дня|вечера|ночи))?\s+(?:до|по|и|[-–])\s+"
        r"([0-2]?\d(?::[0-5]\d)?|" + number + r")"
        r"(?:\s+(утра|дня|вечера|ночи))?\b",
        t,
    )
    if range_match:
        global_periods = set(re.findall(r"\b(утра|дня|вечера|ночи)\b", t))
        global_period = next(iter(global_periods)) if len(global_periods) == 1 else None

        def endpoint(raw, period):
            explicit_clock = ":" in raw
            if explicit_clock:
                hh, mm = map(int, raw.split(":"))
            else:
                hh = int(raw) if raw.isdigit() else NUMBERS.get(raw)
                mm = 0
            if hh is None or not 0 <= hh <= 23 or not 0 <= mm < 60:
                return None
            p = period or global_period
            if p in ("дня", "вечера") and hh < 12:
                hh += 12
            if p == "ночи" and hh == 12:
                hh = 0
            # Morning/evening is not guessed from a day alone for spoken
            # hours; an explicit HH:MM already carries its own clock.
            if not p and not explicit_clock and 1 <= hh <= 11:
                return None
            return hh, mm

        start_hm = endpoint(range_match[1], range_match[2])
        end_hm = endpoint(range_match[3], range_match[4])
        if start_hm is None or end_hm is None:
            return Temporal(precision="unknown", expression=range_match[0],
                            label=range_match[0] + " — уточни время")
        try:
            tzinfo = ZoneInfo(zone)
            start_local = datetime.combine(target, datetime.min.time(), tzinfo).replace(
                hour=start_hm[0], minute=start_hm[1])
            end_local = datetime.combine(target, datetime.min.time(), tzinfo).replace(
                hour=end_hm[0], minute=end_hm[1])
            if not calendar_day and int(start_local.timestamp()) <= stamp:
                start_local += timedelta(days=1)
                end_local += timedelta(days=1)
            if int(end_local.timestamp()) <= int(start_local.timestamp()):
                if end_hm[0] <= start_hm[0]:
                    end_local += timedelta(days=1)
                else:
                    return Temporal(precision="invalid", expression=range_match[0],
                                    label="Некорректный диапазон времени")
            if (datetime.fromtimestamp(start_local.timestamp(), tzinfo).replace(tzinfo=None)
                    != start_local.replace(tzinfo=None)
                    or datetime.fromtimestamp(end_local.timestamp(), tzinfo).replace(tzinfo=None)
                    != end_local.replace(tzinfo=None)):
                return Temporal(precision="invalid", label="Время отсутствует в выбранном часовом поясе")
        except (OverflowError, ValueError, OSError):
            return Temporal(precision="invalid", expression=range_match[0],
                            label="Некорректный диапазон времени")
        label = (start_local.strftime("%d.%m.%Y %H:%M") + "–"
                 + (end_local.strftime("%H:%M") if end_local.date() == start_local.date()
                    else end_local.strftime("%d.%m.%Y %H:%M")) + " (диапазон)")
        return Temporal(int(start_local.timestamp()), int(end_local.timestamp()),
                        "interval", range_match[0], label)
    clocks = list(re.finditer(r"(?<!\d)([0-2]?\d):([0-5]\d)(?!\d)", t))
    if re.search(r"\b\d{1,2}:\d{2}\b", t) and not clocks:
        return Temporal(precision="invalid", label="Некорректное время")
    words = re.search(
        r"\b(?:к|до|в|после|перед|около|не раньше)\s+("
        + number
        + r")(?:\s+час(?:а|ов)?)?(?:\s*(утра|дня|вечера|ночи))?\b",
        t,
    )
    if words and named and words.start() <= named.start() < words.end():
        words = None
    if period_days and (clocks or words or len(hits) != 1):
        return Temporal(precision="unknown", expression=" ".join(hits),
                        label="Уточни день для указанного времени")
    hour = minute = None
    precision = "exact"
    endhour = None
    if len(clocks) == 0 and re.search(r"\bдо\s+вечера\b", t):
        hour, minute, endhour, precision = 18, 0, None, "deadline"
        hits.append("до вечера")
    elif len(clocks) > 1:
        return Temporal(precision="ambiguous", label="Несколько сроков — выбери один")
    if clocks:
        hour, minute = int(clocks[0][1]), int(clocks[0][2])
        hits.append(clocks[0][0])
    elif words:
        raw = words[1]
        hour = int(raw) if raw.isdigit() else NUMBERS.get(raw)
        minute = 0
        tail = t[words.end() :].lstrip()
        extra = re.match(r"(" + number + r")\b", tail)
        if extra:
            explicit_minutes = re.match(r"(" + number + r")\s+минут\w*\b", tail)
            if not explicit_minutes:
                return Temporal(
                    precision="unknown",
                    expression=words[0],
                    label="Уточни полное время с минутами",
                )
            value = explicit_minutes[1]
            minute = int(value) if value.isdigit() else NUMBERS[value]
            if not 0 <= minute < 60:
                return Temporal(precision="invalid", label="Некорректные минуты")
            hits.append(explicit_minutes[0])
        if words[2] in ("вечера", "дня") and hour is not None and hour < 12:
            hour += 12
        if words[2] == "ночи" and hour == 12:
            hour = 0
        if not words[2] and hour is not None and 1 <= hour <= 11:
            if hour <= 6:
                # Colloquial work-day convention: «к пяти», «до шести»,
                # «после пяти» means afternoon/evening (13:00–18:00).
                hour += 12
            else:
                return Temporal(
                    precision="unknown",
                    expression=words[0],
                    label=words[0] + " — уточни утро или вечер",
                )
        hits.append(words[0])
    else:
        for phrase, start, end in (
            ("после обеда", 14, 17),
            ("до обеда", 12, 12),
            ("до конца дня", 23, 23),
            ("утром", 9, 12),
            ("днем", 12, 18),
            ("вечером", 18, 21),
        ):
            if phrase in t:
                hour, minute, endhour, precision = start, 0, end, "approximate"
                hits.append(phrase)
                break
    if re.search(r"после (?:работы|пар)", t):
        return Temporal(
            precision="unknown",
            expression="после работы/пар",
            label="после работы/пар — уточни время",
        )
    if hour is None and hits:
        hour, minute, endhour, precision = 9, 0, 21, "day"
    if hour is None:
        return Temporal()
    if hour > 23:
        return Temporal(precision="invalid", label="Некорректное время")
    if precision == "exact":
        deadline_prefix = False
        if clocks:
            deadline_prefix = bool(re.search(r"\b(?:до|к|не\s+позднее)\s*$", t[: clocks[0].start()]))
        elif words:
            deadline_prefix = bool(words[0].lstrip().startswith(("до ", "к ", "не позднее ")))
        if deadline_prefix:
            precision = "deadline"
    if (clocks and re.search(r"\b(?:после|не раньше)\s+" + re.escape(clocks[0][0]), t)
            or words and words[0].startswith(("после ", "не раньше "))):
        precision = "interval"
        endhour = 23
    local = datetime.combine(target, datetime.min.time(), now.tzinfo).replace(
        hour=hour, minute=minute
    )
    if local.timestamp() <= stamp and not calendar_day:
        local += timedelta(days=1)
    if local.timestamp() <= stamp and precision in ("day", "approximate"):
        return Temporal(
            precision="unknown",
            expression=" ".join(hits),
            label="Начало указанного окна уже прошло — уточни время",
        )
    # Reject nonexistent wall clocks when users explicitly select a DST zone.
    if datetime.fromtimestamp(local.timestamp(), now.tzinfo).replace(
        tzinfo=None
    ) != local.replace(tzinfo=None):
        return Temporal(
            precision="invalid", label="Время отсутствует в выбранном часовом поясе"
        )
    if local.replace(fold=0).utcoffset() != local.replace(fold=1).utcoffset():
        return Temporal(
            precision="ambiguous",
            label="Часы переводятся: уточни первое или второе время",
        )
    expression = " ".join(dict.fromkeys(hits))
    end_local = local.replace(hour=endhour) + timedelta(days=period_days) if endhour else None
    end = int(end_local.timestamp()) if end_local is not None else None
    if period_days and end is not None:
        label = local.strftime("%d.%m.%Y %H:%M") + " – " + end_local.strftime("%d.%m.%Y %H:%M")
        return Temporal(int(local.timestamp()), end, precision, expression, label + " (период)")
    label = local.strftime("%d.%m.%Y %H:%M") + (
        "–" + str(endhour) + ":00 (примерно; напомню в начале)"
        if endhour and endhour != hour
        else (
            " (дедлайн)"
            if precision == "deadline"
            else " (примерно, условный срок)"
            if precision == "approximate"
            else ""
        )
    )
    return Temporal(int(local.timestamp()), end, precision, expression, label)


@dataclass
class Decision:
    intent: str = "conversation"
    assignee: str = "unknown"
    action: str = ""
    confidence: float = 0.0
    decision: str = "ignore"
    reason: str = ""


POLITE_CONDITIONAL = re.compile(r"\b(?:(?:не )?мог(?:ла|ли)? бы|не затруднит (?:тебя|вас))\b")
QUESTION_WORDS = {
    "почему",
    "зачем",
    "когда",
    "где",
    "куда",
    "откуда",
    "как",
    "сколько",
    "скок",
    "какой",
    "какая",
    "какое",
    "какие",
    "какую",
    "каком",
    "чего",
    "кто",
    "что",
    "разве",
    "неужели",
}
STATE_QUESTIONS = {
    "быть",
    "стать",
    "знать",
    "узнать",
    "думать",
    "понимать",
    "понять",
    "помнить",
    "вспомнить",
    "забыть",
    "хотеть",
    "мочь",
    "смочь",
    "успеть",
    "любить",
    "видеть",
    "увидеть",
    "чувствовать",
    "почувствовать",
    "устать",
    "заболеть",
}
PLAN_QUESTIONS = {"поехать", "пойти", "прийти", "вернуться", "остаться"}


def polite_conditional(text):
    """Only the modal 'не' is exempt; another negated action remains negated."""
    match = POLITE_CONDITIONAL.search(text)
    if match is None:
        return None
    prefix, suffix = text[: match.start()], text[match.end() :]
    subjects = re.findall(r"\b(?:я|мы|он|она|они|ты|вы)\b", prefix)
    second_after = bool(re.match(r"\s+(?:ты|вы)\b", suffix))
    if (
        subjects
        and subjects[-1] not in ("ты", "вы")
        and not second_after
        or re.match(r"\s+(?:я|мы|он|она|они)\b", suffix)
        or re.search(r"\b(?:" + "|".join(QUESTION_WORDS) + r")\b", prefix)
    ):
        return None
    if not second_after and not (subjects and subjects[-1] in ("ты", "вы")):
        # A noun before the infinitive may name another assignee ("Петя").
        # With no explicit ты/вы, leave this ambiguous construction unassigned.
        for word in re.findall(r"[а-я]+", suffix)[:12]:
            variants = morphology(word)
            if variants and variants[0][1] == "INFN":
                break
            if variants and variants[0][1] == "NOUN":
                return None
    return match


def future_question(tokens, analyses, text):
    """Main finite predicate must address 'ты/вы', not report a past/state/WH question."""
    if "?" not in text:
        return False, False, False
    finite = [
        (i, variants)
        for i, variants in enumerate(analyses)
        if variants and variants[0][1] == "VERB"
    ]
    if len(finite) != 1:
        return False, False, False
    index, variants = finite[0]
    verb = next(
        (
            p
            for p in variants
            if p[3] == "2per"
            and p[5] == "futr"
            and p[-1] >= max(0.1, variants[0][-1] * 0.5)
        ),
        None,
    )
    if (
        verb is None
        or verb[0] in STATE_QUESTIONS
        or any(
            w in QUESTION_WORDS or w in ("я", "мы", "он", "она", "они")
            for w in tokens[:index]
        )
        or "ли" in tokens[index + 1 : index + 3]
    ):
        return False, False, False
    complement = any(v and v[0][1] in ("NOUN", "INFN") for v in analyses[index + 1 :])
    complement = complement or any(w in ("мне", "нам") for w in tokens[index + 1 :])
    return True, complement, verb[0] in PLAN_QUESTIONS


JOINT_AGREEMENT = re.compile(
    r"^мы(?:\s+с\s+(?:тобой|вами))?\s+(?:договорились|условились|решили)"
    r"\s+(?:(?:вместе|совместно|коллективно)\s+)?(?P<action>[а-я].*)$"
)
AGREEMENT_TIME_NOUNS = {
    "день", "неделя", "месяц", "год", "час", "минута", "секунда",
    "время", "утро", "вечер", "ночь", "обед", "полдень", "полночь",
    "понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье",
}


def joint_agreement(text):
    """A reported agreement needs a concrete future action of its own."""
    match = JOINT_AGREEMENT.fullmatch(text)
    if not match or "?" in text or re.search(
        r"\b(?:не|если|бы|вчера|уже|тогда-то|когда-нибудь|отменили|передумали)\b", text
    ):
        return False
    from memory_eligibility import evidence, SOCIAL, STATE

    _, tokens, verbs, nouns, _ = evidence(match["action"])
    if not tokens or not verbs or not nouns - AGREEMENT_TIME_NOUNS:
        return False
    position, verb = verbs[0]
    if position:
        # A temporal preface before the infinitive («договорились завтра
        # созвониться», «договорились к пяти встретиться») is still the
        # agreed action, not a separate reported event.
        from memory_eligibility import time_fragment
        if not time_fragment(" ".join(tokens[:position])):
            return False
    return verb[1] == "INFN" and verb[0] not in SOCIAL | STATE


def classify_rules(text, role, confirmed=False):
    """Scores are ranking heuristics, not calibrated probabilities."""
    from memory_pragmatics import semantic_text
    t = normalize(semantic_text(text))
    if not t or len(t) > 1200 or t.startswith("/") or CONVERSATIONAL.search(t):
        return Decision(reason="conversation")
    if re.search(
        r'[«»"“”]|\b(?:сказал|сказала|спросил|спросила|попросил|попросила|цитата|цитирую|например|'
        r'представим|если бы|шутка|сарказм|ирони[яию]|ахаха|хаха|написано|сказано)\b',
        t,
    ):
        return Decision(intent="quote_or_hypothetical", reason="not a new instruction")
    if t.startswith('напомни') and re.search(r'\bне\s',t):
        from memory_eligibility import evidence
        _,_,verbs,_,_=evidence(re.sub(r'^напомни(?:\s+мне)?[,: ]*','',t))
        if verbs:return Decision('explicit_reminder','owner',text.strip(),.99,'create','EXPLICIT_NEGATED_REMINDER')
    # Косвенная просьба с явным адресатом, а не любое придаточное «чтобы».
    indirect=INDIRECT_REQUEST.search(t)
    if indirect and not re.search(r'\b(?:не|если|бы)\b',indirect[1]):
        from memory_eligibility import evidence,SOCIAL,STATE
        _,tokens,verbs,nouns,_=evidence(indirect[1])
        practical=any(p[0] not in SOCIAL|STATE and p[1] in ('VERB','INFN') for _,p in verbs)
        if practical and (nouns or any(w in ('мне','нам','ему','ей') for w in tokens)):
            return Decision('request','owner' if role=='peer' else 'peer',text.strip(),.96,'create' if role=='peer' else 'ignore','EXPLICIT_INDIRECT_REQUEST')
    if "?" in t and (CANCEL.search(t) or DONE.search(t)):
        return Decision(
            intent="question", reason="asking about status, not changing it"
        )
    if re.search(
        r"\bне\s+(?:надо|нужно)\b(?:\s+[а-яa-z0-9]+){0,3}\s+"
        r"(?:отменять|переносить|делать|звонить|писать|отправлять|идти|ехать|покупать|платить)\b",
        t,
    ):
        return Decision(intent="negation", reason="negative instruction")
    if CANCEL.search(t):
        return Decision("cancel", confidence=0.95, decision="context")
    if DONE.search(t):
        return Decision("complete", confidence=0.9, decision="context")
    move = MOVE.search(t)
    affirmative_move = bool(move and not re.search(r"\bне\s*$", t[:move.start()]))
    if affirmative_move or re.search(r"\bне раньше\b", t):
        from memory_eligibility import time_fragment
        if time_fragment(t) or (affirmative_move and re.search(r"\b(?:срок|встреч[ау]|созвон|дедлайн|напоминание)\b",t)):
            return Decision("reschedule", confidence=0.85, decision="context")
    if re.fullmatch(r"(?:я )?(?:беру|возьму) (?:это )?на себя[.! ]*|(?:я )?займусь этим[.! ]*|это на мне[.! ]*",t):
        return Decision("confirmation", "owner" if role == "owner" else "peer", confidence=0.95, decision="context")
    if CONFIRM.match(t):
        return Decision("confirmation", confidence=0.9, decision="context")
    # Conditional courtesy «если сможешь, ...» is a request for the action in
    # the main clause, unlike hypothetical «если бы ...» (already handled above
    # for many cases) or an uncertain «если отправлю ...».  The timing parser
    # keeps the deadline conditional and never invents a due timestamp.
    conditional_polite = re.sub(
        r"\bесли\s+(?:сможешь|сможете|получится|будет\s+(?:время|возможность|минутка)|"
        r"не\s+(?:сложно|трудно|удобно)|удобно|выйдет)\b",
        " ",
        t,
    )
    if re.search(r"\b(?:может быть|когда-нибудь|наверное|возможно|если|типа)\b", conditional_polite):
        return Decision(intent="uncertain", reason="uncertain")
    if joint_agreement(t):
        return Decision(
            "joint_plan", "joint", text.strip(), 0.93,
            "suggest", "EXPLICIT_JOINT_AGREEMENT",
        )
    if re.match(r"^(?:я\s+)?предлагаю\b", t):
        from memory_eligibility import evidence, SOCIAL, STATE
        _, _, offer_verbs, offer_nouns, _ = evidence(t)
        if (
            any(p[1] == "INFN" and p[0] not in SOCIAL | STATE for _, p in offer_verbs)
            and not re.search(r"\bне\s", t)
        ):
            return Decision(
                "joint_plan", "joint", text.strip(), 0.72,
                "suggest", "EXPLICIT_JOINT_AGREEMENT",
            )
    protective = bool(re.search(r"\bне забудь(?:те)?\b|\bне забыть\b", t))
    protective_self = protective and not re.search(r"\bне забудь(?:те)?\b", t)
    polite = polite_conditional(t)
    negative_text = (
        t
        if polite is None or not polite[0].startswith("не ")
        else t[: polite.start()] + t[polite.start() + 2 :]
    )
    if re.search(r"\bне\s+(?!забудь|забуду|забудем|забыть|позднее)", negative_text):
        return Decision(intent="negation", reason="negative")
    if re.search(
        r"\b(?:он|она|они|ему|ей|им|петя|вася)\b(?:\s+[а-яёa-z0-9:-]+){0,5}\s+"
        r"(?:долж\w*|обязан\w*|собира\w*|планир\w*|хочет|хотят|обещ\w*|пообещ\w*|решил\w*|"
        r"говорит|говорят|сказал[аи]?|нужно|надо|необходимо|будет|будут|сделает|сделают|"
        r"отправит|отправят|позвонит|позвонят|подготовит|подготовят)",
        t,
    ):
        return Decision(intent="third_party", assignee="third_party")
    effective = strip_temporal_subordinate(t)
    tokens = re.findall(r"[а-яёa-z]+(?:-(?:нибудь|либо|то))?", effective)[:80]
    content_tokens=[v for v in tokens if v not in FILLERS and v not in ('ну','короче')]
    if content_tokens and content_tokens[0] in QUESTION_WORDS:
        return Decision(intent='question',reason='WH_QUESTION_NOT_ASSIGNMENT')
    analyses = [morphology(w) for w in tokens]
    contextual = [
        contextual_analysis(w, tokens[i - 1] if i else None) if morphology(w) else None
        for i, w in enumerate(tokens)
    ]
    contextual_variants = []
    for index, variants in enumerate(analyses):
        selected = contextual[index]
        if selected is None:
            contextual_variants.append(())
        elif selected[1] == "VERB":
            # When morphology selects a verb reading, keep all verb
            # interpretations (e.g. «сходим» = present/future/imperative);
            # do not promote a noun homonym such as «смету» to a verb.
            contextual_variants.append(variants)
        else:
            contextual_variants.append((selected,))
    imperative = any(
        variants
        and any(
            p[2] == "impr" and p[-1] >= max(0.05, variants[0][-1] * 0.5)
            for p in variants
        )
        and not (
            index > 0
            and tokens[index - 1] in ("я", "мы", "он", "она", "они", "ты", "вы")
            and any(p[5] == "past" for p in variants)
        )
        for index, variants in enumerate(analyses)
    )
    first = any(
        any(p[3] == "1per" and p[5] == "futr" and p[-1] >= 0.05 for p in variants)
        for variants in contextual_variants
    )
    plural = any(
        any(p[3] == "1per" and p[4] == "plur" and p[-1] >= 0.1 for p in variants)
        for variants in contextual_variants
    )
    infinitive = any(any(p[1] == "INFN" for p in variants) for variants in analyses)
    future_request, future_complement, plan_question = future_question(
        tokens, analyses, effective
    )
    explicit = effective.startswith("напомни")
    request = bool(
        polite
        or future_request
        or re.search(r"\b(?:сможешь|можешь|будь добр|прошу|пожалуйста)\b", t)
    )
    if request and not polite and not imperative and not infinitive and not future_request:
        # «Пожалуйста, завтра будет холодно» не содержит просьбы. Голая
        # модальная просьба «сможешь?» остаётся неоднозначным кандидатом.
        if not re.search(r'\b(?:можешь|сможешь|прошу)\b',t):
            return Decision(reason='POLITENESS_WITHOUT_ACTION')
    obligation = bool(
        re.search(r"\b(?:нужно|надо|необходимо|должен|должна|обязан\w*|дедлайн)\b", t)
    )
    collective = (
        (plural and first)
        or "давай" in tokens
        or bool(re.search(r"\b(?:созвон|встреча|обсудим|встречаемся)\b", t))
    )
    ask_imperative = bool(content_tokens and content_tokens[0] in {
        "скажи", "скажите", "подскажи", "подскажите", "ответь", "ответьте",
        "спроси", "спросите", "узнай", "узнайте", "расскажи", "расскажите",
        "поясни", "поясните", "объясни", "объясните",
    })
    if "?" in t and not (request or confirmed or (imperative and not ask_imperative) or collective):
        return Decision(intent="question")
    if first and not plural and not imperative and not request:
        assignee = "owner" if role == "owner" else "peer"
        return Decision(
            "commitment",
            assignee,
            text.strip(),
            0.93,
            "create" if assignee == "owner" else "ignore",
        )
    if obligation and infinitive and "нам" in tokens:
        collective = True
    if collective:
        return Decision(
            "joint_plan",
            "joint",
            text.strip(),
            0.93 if confirmed else 0.72,
            "create" if confirmed else "suggest",
        )
    if explicit:
        if (
            len([w for w in tokens if w not in FILLERS and w not in ("напомни", "мне")])
            < 1
        ):
            return Decision(
                "explicit_reminder",
                "owner",
                text.strip(),
                0.65,
                "suggest",
                "missing action",
            )
        return Decision("explicit_reminder", "owner", text.strip(), 0.99, "create")
    if imperative or request or (protective and not (role == "owner" and protective_self)):
        if role == "owner":
            return Decision("delegation", "peer", text.strip(), 0.9, "ignore")
        if (
            len([w for w in tokens if w not in FILLERS]) < 2
            or future_request
            and (not future_complement or plan_question)
            or request
            and not (imperative or infinitive or future_request)
        ):
            return Decision(
                "request",
                "owner",
                text.strip(),
                0.65,
                "suggest",
                "missing action or object",
            )
        return Decision(
            "request" if request or protective else "instruction",
            "owner",
            text.strip(),
            0.97 if imperative or protective else 0.9,
            "create",
        )
    if obligation and infinitive:
        if role == "owner":
            return Decision("obligation", "owner", text.strip(), 0.91, "create")
        return Decision("obligation", "unknown", text.strip(), 0.65, "suggest")
    return Decision()


def action_text(text, when):
    t = strip_temporal_subordinate(text.strip())
    t = re.sub(r"^напомни(?:\s+мне)?(?:[\s,:-]+(?:про|о|об))?[\s,:-]*", "", t, flags=re.I)
    # Remove complete temporal spans, including their prepositions, so the
    # compact action body never keeps dangling «до»/«в»/«к».
    number_alt = "|".join(sorted(NUMBERS, key=len, reverse=True))
    temporal_patterns = (
        r"\bчерез\s+(?:полчаса|час|минуту|неделю|пару\s+(?:часов|минут|дней)|"
        r"(?:\d+|[а-яё]+)\s+(?:минут\w*|час\w*|дн\w*|день|недел\w*))\b",
        r"\bчас(?:а|ов)?\s+через\s+(?:\d{1,3}|[а-яё]+)\b",
        r"\bв\s+течение\s+(?:получаса|часа|дня|недели|(?:\d+|[а-яё]+)\s+(?:минут\w*|час\w*|дн\w*|день|недел\w*))\b",
        r"\b(?:до|к|ко|после)\s+(?:вечера|обеда|конца\s+(?:дня|недели|месяца))\b",
        r"\bпосле\s+обеда\b",
        r"\bна\s+(?:следующей\s+неделе|выходных)\b",
        r"\bс\s+утра\b",
        r"\b(?:в|до|к)\s*\d{1,2}:\d{2}\b",
        r"\b(?:к|до|в|после|перед|около|не\s+раньше|не\s+позднее)\s+"
        r"(?:\d{1,2}(?!:\d{2})|(?:" + number_alt + r"))"
        r"(?:\s+час(?:а|ов)?)?(?:\s*(?:утра|дня|вечера|ночи))?\b",
        r"\b(?:сегодня|завтра|послезавтра)(?:\s+(?:утром|вечером|днем|ночью))?\b",
        r"\b(?:в|во|до|к|ко|на|после|перед|через|около|не\s+позднее)\s+"
        r"(?:понедельник\w*|вторник\w*|сред[а-яё]*|четверг\w*|пятниц\w*|суббот\w*|"
        r"воскресень\w*|\d{1,2}(?!:\d{2})(?:\s+(?:января|февраля|марта|апреля|мая|июня|июля|"
        r"августа|сентября|октября|ноября|декабря))?)\b",
        r"\b\d{1,2}\s+(?:января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря)\b",
    )
    for pattern in temporal_patterns:
        t = re.sub(pattern, " ", t, flags=re.I)
    if when.expression:
        for expr in re.split(r"\s{2,}", when.expression):
            t = re.sub(re.escape(expr), " ", t, flags=re.I)
    # Cleanup for any standalone temporal preposition left at a boundary.
    t = re.sub(
        r"(?:^|(?<=[,\s]))(?:(?:до|к|ко|в|во|на|через|после|перед|около|не\s+раньше|не\s+позднее)\s*)+(?=$|[,.;!?])",
        " ",
        t,
        flags=re.I,
    )
    t = re.sub(
        r"^\s*(?:до|к|ко|в|во|на|через|после|перед|около|не\s+раньше|не\s+позднее)\s+",
        "",
        t,
        flags=re.I,
    )
    # Strip detached conversational prefaces/requests and trailing politeness
    # fillers from the action body; these are not part of the task itself.
    t = re.sub(
        r"^\s*(?:(?:слушай|слышь|слышишь|короче|ну|блин|бля|ок|ладно|так|просто|"
        r"честно|срочно|пожалуйста|плиз|пж|пжлст|также|ещё|еще)\b[\s,!—:-]*)+",
        "",
        t,
        flags=re.I,
    )
    t = re.sub(
        r"(?:[\s,]+(?:пожалуйста|плиз|пж|пжлст|ага|ок|хорошо|срочно|спасибо\s+заранее))+[\s.!?]*$",
        "",
        t,
        flags=re.I,
    )
    t = re.sub(r"\s+([,.;!?])", r"\1", t)
    return re.sub(r"\s+", " ", t).strip(" ,.!?;:-")[:400] or text.strip()[:400]


def _classify_candidate(text, role, confirmed=False):
    from memory_eligibility import exclusion

    blocked = exclusion(text)
    if blocked:
        return Decision(reason=blocked)
    decision = classify_rules(text, role, confirmed)
    # Hard exclusions and assignee decisions always prevail over the learned score.
    if decision.intent not in ("conversation", "delegation"):
        return decision
    from journal_classifier import model

    classifier = model()
    if classifier is None:
        return decision
    label, rank = classifier.predict(normalize(text), role)
    if (
        label == "explicit_reminder"
        and rank >= 0.85
        and "напомни" in normalize(text).split()
    ):
        return Decision(
            label,
            "owner",
            text.strip(),
            rank,
            "create",
            "local classifier plus explicit request",
        )
    if (
        decision.intent == "conversation"
        and role == "peer"
        and label in ("instruction", "request", "joint_plan")
        and rank >= 0.9
    ):
        from journal_classifier import actionability_model
        guard = actionability_model()
        if guard is not None:
            candidate, threshold = guard
            predicted, score = candidate.predict(normalize(text), role)
            positive = score if predicted == "positive" else 1-score
            if positive < threshold:
                return Decision(reason="LEARNED_NON_ACTIONABLE_SUGGESTION")
        return Decision(
            label,
            "joint" if label == "joint_plan" else "owner",
            text.strip(),
            rank,
            "suggest",
            "model suggestion; confirmation required",
        )
    return decision


def classify(text, role, confirmed=False, mode="balanced"):
    """2.5.6: user-facing sensitivity modes are removed; behaviour is uniform.

    The ``mode`` argument stays accepted for API/backward compatibility only and
    never changes admission.  Unknown values cannot widen or narrow the gate.
    """
    from memory_eligibility import eligibility

    from memory_v5 import refine
    decision = eligibility(text, role, _classify_candidate(text, role, confirmed), "uniform", confirmed)
    return refine(text, role, decision, "uniform", confirmed)
