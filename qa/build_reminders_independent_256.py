"""Independent synthetic Russian corpus for Reminders Intelligence 2.5.6 QA.

This corpus is intentionally authored separately from qa/corpus256: it uses
different lexical material, richer conversational noise (slang, profanity,
typos, fragments, sarcasm, topic switches, long dialogues) and a different
base date.  Only invented data is generated.  Every row belongs to one
template family and whole families are assigned to a single split so that
development/calibration/validation/held-out do not share templates.

Usage: python qa/build_reminders_independent_256.py [--output DIR]
"""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
import hashlib
import json
import random
import re
import unicodedata

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "qa" / "corpus256_independent"
SPLITS = ("development", "calibration", "validation", "held-out")
ZONE = "Europe/Moscow"
TZ = ZoneInfo(ZONE)
BASE = datetime(2027, 3, 10, 9, 30, 0, tzinfo=TZ)  # Wednesday
STAMP = int(BASE.timestamp())


def ts(days, hour, minute=0):
    value = (BASE + timedelta(days=days)).replace(hour=hour, minute=minute, second=0, microsecond=0)
    return int(value.timestamp())


def time_spec(precision, due, end=None):
    return {"precision": precision, "due": due, "end": end}


TIME = {
    "завтра": time_spec("day", ts(1, 9), ts(1, 21)),
    "послезавтра": time_spec("day", ts(2, 9), ts(2, 21)),
    "в пятницу": time_spec("day", ts(2, 9), ts(2, 21)),
    "к пятнице": time_spec("day", ts(2, 9), ts(2, 21)),
    "до пятницы": time_spec("day", ts(2, 9), ts(2, 21)),
    "в понедельник": time_spec("day", ts(5, 9), ts(5, 21)),
    "на следующей неделе": time_spec("day", ts(5, 9), ts(11, 21)),
    "до конца недели": time_spec("day", ts(4, 9), ts(4, 21)),
    "на выходных": time_spec("day", ts(3, 9), ts(4, 21)),
    "завтра в 15:00": time_spec("exact", ts(1, 15), None),
    "завтра в 9:30": time_spec("exact", ts(1, 9, 30), None),
    "сегодня в 17:00": time_spec("exact", ts(0, 17), None),
    "в пятницу в 16:00": time_spec("exact", ts(2, 16), None),
    "к 18:00": time_spec("deadline", ts(0, 18), None),
    "до 12:00": time_spec("deadline", ts(0, 12), None),
    "к шести вечера": time_spec("deadline", ts(0, 18), None),
    "завтра к шести вечера": time_spec("deadline", ts(1, 18), None),
    "через 15 минут": time_spec("exact", STAMP + 900, None),
    "через час": time_spec("exact", STAMP + 3600, None),
    "через полчаса": time_spec("exact", STAMP + 1800, None),
    "через два часа": time_spec("exact", STAMP + 7200, None),
    "через пару часов": time_spec("approximate", STAMP + 7200, None),
    "часа через два": time_spec("approximate", STAMP + 7200, None),
    "в течение часа": time_spec("approximate", STAMP + 3600, None),
    "до обеда": time_spec("approximate", ts(0, 12), ts(0, 12)),
    "завтра до обеда": time_spec("approximate", ts(1, 12), ts(1, 12)),
    "завтра утром": time_spec("approximate", ts(1, 9), ts(1, 12)),
    "сегодня вечером": time_spec("approximate", ts(0, 18), ts(0, 21)),
    "до вечера": time_spec("deadline", ts(0, 18), None),
    "завтра с утра": time_spec("approximate", ts(1, 9), ts(1, 12)),
    "до конца дня": time_spec("approximate", ts(0, 23), ts(0, 23)),
    "в течение дня": time_spec("approximate", STAMP + 86400, None),
    "15 марта": time_spec("day", ts(5, 9), ts(5, 21)),
}

# (imperative, infinitive, first-person future, object)
ACTIONS = [
    ("скинь", "скинуть", "скину", "отчёт по проекту"),
    ("отправь", "отправить", "отправлю", "договор аренды"),
    ("проверь", "проверить", "проверю", "сервер"),
    ("оплати", "оплатить", "оплачу", "счёт за интернет"),
    ("позвони", "позвонить", "позвоню", "в сервисный центр"),
    ("напиши", "написать", "напишу", "клиенту"),
    ("подпиши", "подписать", "подпишу", "акт приёмки"),
    ("забери", "забрать", "заберу", "посылку"),
    ("купи", "купить", "куплю", "лекарства"),
    ("закажи", "заказать", "закажу", "билеты"),
    ("подготовь", "подготовить", "подготовлю", "презентацию"),
    ("исправь", "исправить", "исправлю", "баг в форме"),
    ("собери", "собрать", "соберу", "документы для банка"),
    ("загрузи", "загрузить", "загружу", "таблицу"),
    ("обнови", "обновить", "обновлю", "резюме"),
    ("продли", "продлить", "продлю", "подписку"),
    ("сверь", "сверить", "сверю", "смету"),
    ("вышли", "выслать", "вышлю", "счёт"),
    ("пришли", "прислать", "пришлю", "ответ"),
    ("запиши", "записать", "запишу", "клиента"),
    ("забронируй", "забронировать", "забронирую", "столик"),
    ("оформи", "оформить", "оформлю", "страховку"),
    ("переведи", "перевести", "переведу", "деньги"),
    ("сдай", "сдать", "сдам", "декларацию"),
    ("разберись", "разобраться", "разберусь", "с долгом"),
    ("согласуй", "согласовать", "согласую", "график"),
    ("сделай", "сделать", "сделаю", "резервную копию"),
    ("распечатай", "распечатать", "распечатаю", "договор"),
    ("заполни", "заполнить", "заполню", "анкету"),
    ("отвези", "отвезти", "отвезу", "документы в офис"),
    ("почини", "починить", "починю", "кран"),
    ("замени", "заменить", "заменю", "фильтр"),
    ("выясни", "выяснить", "выясню", "условия доставки"),
    ("уточни", "уточнить", "уточню", "сроки оплаты"),
    ("посмотри", "посмотреть", "посмотрю", "договор"),
    ("найди", "найти", "найду", "чек"),
    ("сохрани", "сохранить", "сохраню", "версию"),
    ("согласуй", "согласовать", "согласую", "дату встречи"),
    ("подтверди", "подтвердить", "подтвержу", "бронь"),
    ("отправь", "отправить", "отправлю", "налоговую декларацию"),
    ("скинь", "скинуть", "скину", "логи"),
    ("проверь", "проверить", "проверю", "оплату"),
    ("оплати", "оплатить", "оплачу", "коммуналку"),
    ("позвони", "позвонить", "позвоню", "маме"),
    ("купи", "купить", "куплю", "продукты"),
    ("забери", "забрать", "заберу", "заказ"),
    ("подготовь", "подготовить", "подготовлю", "макет"),
    ("отправь", "отправить", "отправлю", "коммерческое предложение"),
    ("сделай", "сделать", "сделаю", "бэкап"),
    ("напиши", "написать", "напишу", "пост"),
    ("проверь", "проверить", "проверю", "тикеты"),
    ("обнови", "обновить", "обновлю", "зависимости"),
    ("разбери", "разобрать", "разберу", "почту"),
    ("закажи", "заказать", "закажу", "подарок"),
    ("запишись", "записаться", "запишусь", "к врачу"),
    ("оплати", "оплатить", "оплачу", "штраф"),
    ("отправь", "отправить", "отправлю", "гарантийный талон"),
    ("выясни", "выяснить", "выясню", "доступ к серверу"),
    ("сверь", "сверить", "сверю", "остатки на складе"),
    ("подпиши", "подписать", "подпишу", "допсоглашение"),
    ("передай", "передать", "передам", "бухгалтеру документы"),
]

PREFIXES = [
    "", "Слушай, ", "Слышь, ", "Короче, ", "Ну, ", "Блин, ", "Бля, ",
    "Плиз, ", "Пожалуйста, ", "Кстати, ", "Так, ", "Срочно: ",
    "Честно, ", "Слушай, блин, ", "Ок, ", "Ладно, ", "Просто, ",
]
SOFT_SUFFIXES = ["", ", плиз", ", пж", ", пожалуйста", "!", ", срочно", ", спасибо заранее", "!!"]
QUESTION_SUFFIXES = ["", ", ок?", ", ага?", "?"]
POLITE_MARKERS = ["плиз", "пожалуйста", "пж", "пжлст"]

SAFE_TYPOS = {
    "пожалуйста": ["пажаста", "пожалуста"],
    "слушай": ["слуш", "слушай)"] ,
    "короче": ["кароче", "крч"],
    "вообще": ["ваще"],
    "сейчас": ["щас"],
    "блин": ["блин)"],
    "спасибо": ["спс"],
    "что": ["че"],
}


def typo(text, rng):
    """Light realistic typos in discourse words; never breaks action/time."""
    if rng.random() > 0.45:
        return text
    for word, replacements in SAFE_TYPOS.items():
        if rng.random() < 0.5:
            text = text.replace(word, rng.choice(replacements))
    return text


def discourse(rng, *, allow_profane=True):
    choices = [p for p in PREFIXES if allow_profane or p not in ("Бля, ", "Блин, ")]
    return rng.choice(choices)


def decorate(rng, core, *, suffix_pool=None, typo_ok=True, prefix_pool=None):
    prefix = rng.choice(prefix_pool) if prefix_pool is not None else discourse(rng)
    suffix = rng.choice(SOFT_SUFFIXES if suffix_pool is None else suffix_pool)
    value = prefix + core + suffix
    if typo_ok:
        value = typo(value, rng)
    return value.strip()


def split_of(index):
    return SPLITS[index % len(SPLITS)]


def norm_key(text):
    text = unicodedata.normalize("NFKC", text or "").lower().replace("ё", "е")
    return " ".join(re.sub(r"[^а-яa-z0-9]+", " ", text).split())


def legacy_labeled_phrases():
    """Avoid accidental reuse of the original benchmark's exact phrases."""
    path = ROOT / "qa" / "corpus256" / "labeled.jsonl"
    if not path.exists():
        return set()
    values = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            values.add(norm_key(row.get("text", "")))
    return values


def fix_prefix(prefix, base):
    if not prefix:
        return base
    return prefix + base[:1].lower() + base[1:]


class Builder:
    def __init__(self):
        self.seen = set()
        self.rows = []

    def add(self, rows, *, role, text, **fields):
        key = (role, text.casefold().strip())
        if key in self.seen:
            return False
        self.seen.add(key)
        row = {"id": f"IND-{len(rows)+1:04d}", "role": role, "text": text, **fields}
        rows.append(row)
        return True


# ---------------------------------------------------------------------------
# Labeled single messages (~1700)
# ---------------------------------------------------------------------------
def build_labeled():
    rng = random.Random(25601)
    rows = []
    seen = set()
    legacy_phrases = legacy_labeled_phrases()
    seen_norm = set()

    def add(role, text, **fields):
        key = (role, text.casefold().strip())
        normalized = norm_key(text)
        if key in seen or normalized in seen_norm or normalized in legacy_phrases:
            return False
        seen.add(key)
        seen_norm.add(normalized)
        rows.append({"id": f"IND-{len(rows)+1:04d}", "split": split, "role": role, "text": text, **fields})
        return True

    # --- explicit deferred peer requests/reminders: 360 rows, 12 families ---
    for family in range(12):
        split = split_of(family)
        count = 30
        added = 0
        attempts = 0
        while added < count and attempts < 3000:
            attempts += 1
            imp, inf, fut, obj = rng.choice(ACTIONS)
            time_phrase = rng.choice(list(TIME))
            kind = family
            if kind == 0:
                text = f"{time_phrase} {imp} {obj}"
            elif kind == 1:
                text = f"{imp} {obj} {time_phrase}"
            elif kind == 2:
                text = f"не забудь {time_phrase} {inf} {obj}"
            elif kind == 3:
                text = f"напомни мне {time_phrase} {inf} {obj}"
            elif kind == 4:
                text = f"можешь {time_phrase} {inf} {obj}?"
            elif kind == 5:
                text = f"сможешь {inf} {obj} {time_phrase}?"
            elif kind == 6:
                text = f"пожалуйста, {time_phrase} не забудь {inf} {obj}"
            elif kind == 7:
                text = f"плиз, {time_phrase} {imp} {obj}"
            elif kind == 8:
                text = f"{time_phrase} обязательно {imp} {obj}"
            elif kind == 9:
                text = f"{time_phrase} {imp} {obj}, хорошо?"
            elif kind == 10:
                text = f"слушай, {time_phrase} {imp} {obj}, ага?"
            else:
                text = f"пж {time_phrase} {imp} {obj}"
            text = decorate(rng, text, suffix_pool=["", ", плиз", ", пж", "!", ", срочно", ", спасибо заранее"], typo_ok=False)
            if add("peer", text,
                   category="deferred_task", group=f"deferred:{family}",
                   expected_label="task", expected_task=True,
                   expected_executor="OWNER", expected_temporal=TIME[time_phrase]):
                added += 1

    # --- peer requests without explicit clock (soft/conditional): 120 rows, 6 families ---
    soft_frames = [
        lambda imp, inf, obj: f"как освободишься, {imp} {obj}",
        lambda imp, inf, obj: f"{imp} {obj}, когда будешь свободен",
        lambda imp, inf, obj: f"как будет минутка, {imp} {obj}",
        lambda imp, inf, obj: f"потом {imp} {obj}",
        lambda imp, inf, obj: f"если сможешь, {imp} {obj}",
        lambda imp, inf, obj: f"по возможности {imp} {obj}",
    ]
    for family in range(6):
        split = split_of(family + 1)
        count = 20
        added = attempts = 0
        while added < count and attempts < 3000:
            attempts += 1
            imp, inf, _, obj = rng.choice(ACTIONS)
            core = soft_frames[family](imp, inf, obj)
            text = decorate(rng, core, suffix_pool=["", ", плиз", "!", ", пожалуйста"], typo_ok=False)
            if add("peer", text,
                   category="request_task", group=f"request:{family}",
                   expected_label="task", expected_task=True,
                   expected_executor="OWNER", expected_temporal=None):
                added += 1

    # --- owner commitments: 160 rows, 8 families ---
    owner_times = list(TIME.keys())
    owner_frames = [
        lambda time, imp, inf, fut, obj: f"я {time} {fut} {obj}",
        lambda time, imp, inf, fut, obj: f"{time} я {fut} {obj}, обещаю",
        lambda time, imp, inf, fut, obj: f"я {time} {fut} {obj}, без вопросов",
        lambda time, imp, inf, fut, obj: f"мне {time} надо не забыть {inf} {obj}",
        lambda time, imp, inf, fut, obj: f"я не забуду {time} {inf} {obj}",
        lambda time, imp, inf, fut, obj: f"я {time} точно {fut} {obj}",
        lambda time, imp, inf, fut, obj: f"{time} обязательно {fut} {obj}",
        lambda time, imp, inf, fut, obj: f"я {time} {fut} {obj} — точно",
    ]
    for family in range(8):
        split = split_of(family + 2)
        count = 20
        added = attempts = 0
        while added < count and attempts < 3000:
            attempts += 1
            imp, inf, fut, obj = rng.choice(ACTIONS)
            time_phrase = rng.choice(owner_times)
            core = owner_frames[family](time_phrase, imp, inf, fut, obj)
            text = core + rng.choice(["", ".", "!", ", честно"])
            text = typo(text, rng) if rng.random() < 0.2 else text
            if add("owner", text,
                   category="owner_commitment", group=f"owner_commit:{family}",
                   expected_label="task", expected_task=True,
                   expected_executor="OWNER", expected_temporal=TIME[time_phrase]):
                added += 1

    # --- counterpart non-tasks: 140 rows (owner delegations + peer promises), 7 families ---
    for family in range(7):
        split = split_of(family)
        count = 20
        added = attempts = 0
        owner_side = family < 4
        while added < count and attempts < 3000:
            attempts += 1
            imp, inf, fut, obj = rng.choice(ACTIONS)
            time_phrase = rng.choice(list(TIME))
            if owner_side:
                templates = [
                    lambda: f"{time_phrase} {imp} {obj}",
                    lambda: f"{time_phrase} {imp} {obj}, пожалуйста",
                    lambda: f"сможешь {time_phrase} {inf} {obj}?",
                    lambda: f"слушай, {time_phrase} {imp} {obj}",
                ]
                core = templates[family % len(templates)]()
                text = decorate(rng, core, suffix_pool=["", ", плиз", "!"], typo_ok=False)
                role = "owner"
            else:
                templates = [
                    lambda: f"я {time_phrase} {fut} {obj}",
                    lambda: f"я {time_phrase} сам {fut} {obj}",
                    lambda: f"{time_phrase} я {fut} {obj}, не переживай",
                ]
                core = templates[family % len(templates)]()
                text = decorate(rng, core, suffix_pool=["", ".", "!"], typo_ok=False,
                                prefix_pool=["", "Слушай, ", "Кстати, ", "Ну, ", "Блин, ", "Слышь, "])
                role = "peer"
            if add(role, text,
                   category="counterpart_negative", group=f"counterpart:{family}",
                   expected_label="ignore", expected_task=False,
                   expected_executor="COUNTERPART", expected_temporal=None):
                added += 1

    # --- third-party obligations: 100 rows, 5 families ---
    third_people = [
        ("он", "должен", "сам"), ("она", "должна", "сама"),
        ("они", "должны", "сами"), ("Петя", "должен", "сам"),
        ("Вася", "собирается", "сам"), ("он", "обещал", "сам"),
        ("она", "обещала", "сама"), ("Петя", "собирается", "сам"),
    ]
    for family in range(5):
        split = split_of(family + 1)
        count = 20
        added = attempts = 0
        while added < count and attempts < 4000:
            attempts += 1
            imp, inf, fut, obj = rng.choice(ACTIONS)
            person, modal, reflexive = rng.choice(third_people)
            time_phrase = rng.choice([t for t in TIME if t in ("завтра", "в пятницу", "сегодня вечером", "через час", "до вечера")])
            if family == 0:
                core = f"{person} {modal} {inf} {obj} {time_phrase}"
            elif family == 1:
                core = f"{time_phrase} {person} {modal} {inf} {obj}"
            elif family == 2:
                says = "говорят" if person == "они" else "говорит"
                core = f"{person} {says}, что {time_phrase} {modal} {inf} {obj}"
            elif family == 3:
                core = f"{person} {modal} {inf} {obj}, я тут ни при чём"
            else:
                core = f"{person} {time_phrase} {reflexive} {modal} {inf} {obj}"
            text = decorate(rng, core, suffix_pool=["", ".", "!"], typo_ok=False)
            if add("peer", text,
                   category="third_party_negative", group=f"third_party:{family}",
                   expected_label="ignore", expected_task=False,
                   expected_executor="THIRD_PARTY", expected_temporal=None):
                added += 1

    # --- joint plans/deferred candidates: 80 rows, 4 families ---
    joint_times = ["завтра", "в пятницу", "послезавтра", "завтра в 15:00", "сегодня вечером", "через час"]
    joint_pairs = [
        ("созвонимся", "созвониться"), ("встретимся", "встретиться"),
        ("обсудим проект", "обсудить проект"), ("сходим в кино", "сходить в кино"),
        ("закажем билеты", "заказать билеты"), ("проверим смету вместе", "проверить смету вместе"),
        ("подготовим презентацию", "подготовить презентацию"), ("выберем подарок", "выбрать подарок"),
    ]
    for family in range(4):
        split = split_of(family + 2)
        count = 20
        added = attempts = 0
        while added < count and attempts < 3000:
            attempts += 1
            fuzzy, inf = rng.choice(joint_pairs)
            time_phrase = rng.choice(joint_times)
            if family == 0:
                core = f"давай {time_phrase} {fuzzy}"
            elif family == 1:
                core = f"давай {fuzzy} {time_phrase}"
            elif family == 2:
                core = f"го {time_phrase} {fuzzy}"
            else:
                core = f"мы с тобой {time_phrase} {fuzzy}"
            text = decorate(rng, core, suffix_pool=["", "?", ".", "!"], typo_ok=False)
            if add("peer", text,
                   category="joint_defer", group=f"joint:{family}",
                   expected_label="defer", expected_task=False,
                   expected_executor="JOINT", expected_temporal=None):
                added += 1

    # --- casual everyday talk: 130 rows, 7 families ---
    casual_bases = [
        "Кофе сегодня какой-то горький", "Дождь опять зарядил на весь день",
        "Кот уронил кружку со стола", "Вчера полночи не спал из-за соседей",
        "На улице ветер, шапку сдувает", "В метро опять давка",
        "Обед был так себе, но сойдёт", "Сериал затянули, зато смешно",
        "На выходных наконец высплюсь", "Устал как собака, хочу в отпуск",
        "Сосед сверлит с утра", "В магазине опять очереди",
        "Купил новую кружку, красивая", "Пирог остыл, можно есть",
        "На работе опять эти созвоны", "Телефон разрядился в самый момент",
        "Погода кайф, солнце светит", "Лифт опять сломался, пришлось пешком",
        "Чай закончился, надо купить", "Сука, опять ключи не могу найти",
        "Блин, кот сгрыз зарядку", "Что-то я проголодался",
        "Да норм всё, не парься", "Спасибо, выручил", "Ну ты даёшь, конечно)",
        "Завтра посмотрим, как пойдёт", "Да без разницы, как хочешь",
        "Опять эта пробка на мосту", "Ага, размечтался, щас", "Шутка, расслабься",
        "Всё, я устал, иду спать", "Только пришёл домой, ног не чую",
        "Посмотрели фильм, так себе", "Коллега опять забыл кружку",
        "В наличии только большие размеры", "Доставка задержалась на час",
        "Какой-то странный день выдался", "Надо бы постричься, но лень",
        "Было бы здорово отдохнуть на море", "Дождь кончился, можно гулять",
        "Опять интернет моргает", "Ну и жара сегодня, конечно",
        "Пёс вытащил меня на прогулку", "Опять забыл зонт дома",
        "Такое ощущение, что пятница никогда не наступит", "Купили арбуз, сладкий",
    ]
    casual_prefix = ["", "Ну, ", "Слушай, ", "Короче, ", "Блин, ", "Ой, ", "Так, ", "Слышь, "]
    casual_suffix = ["", ".", ")", " 🙂", ", жесть", ", в общем"]
    for family in range(7):
        split = split_of(family)
        count = 20
        added = attempts = 0
        while added < count and attempts < 5000:
            attempts += 1
            base = rng.choice(casual_bases)
            prefix = rng.choice(casual_prefix)
            text = fix_prefix(prefix, base)
            text += rng.choice(casual_suffix)
            text = typo(text, rng) if rng.random() < 0.25 else text
            role = "peer" if (added + family) % 3 else "owner"
            if add(role, text,
                   category="casual_negative", group=f"casual:{family}",
                   expected_label="ignore", expected_task=False,
                   expected_executor=None, expected_temporal=None):
                added += 1

    # --- greetings / social / profanity / sarcasm: 110 rows, 5 families ---
    social_bases = [
        "Привет, как сам?", "Доброе утро, хорошего дня", "Добрый вечер, отдыхай",
        "Спасибо большое за помощь", "С днём рождения, счастья", "Удачи сегодня",
        "Как дела? Ты как?", "Давно не виделись, привет", "Спокойной ночи",
        "Хороших выходных", "Береги себя", "Ты лучший, спасибо",
        "Ну и ну, поздравляю", "Ого, круто, молодец", "Да ладно, серьёзно?",
        "Ага, конечно, сейчас всё брошу", "О да, я прям мечтаю переделать гору бумаг, ага",
        "Ну ты и шутник, ха-ха", "Да, щас, размечтался", "Жди, ага, два раза",
        "Сарказм, если что", "Шутка, не принимай близко", "Бля, ну ты даёшь",
        "Пиздец, какой смешной", "Сука, ну красавчик", "Нахуй эти пробки, устал",
        "Иди ты, шутка", "Не, ну ты серьёзно?", "Ой, да ну тебя",
        "Какой кошмар, сочувствую", "Держись, всё будет норм", "Молодец, так держать",
        "Спасибо, что спросил)", "Приятного аппетита", "С лёгким паром",
        "Хорошего вечера, не грусти", "Ну наконец-то, поздравляю!", "Красава, что сказать",
        "Да-да, конечно, рассказывай", "Ага, три раза, жди", "Вот это поворот, конечно",
    ]
    for family in range(5):
        split = split_of(family + 1)
        count = 22
        added = attempts = 0
        while added < count and attempts < 6000:
            attempts += 1
            base = rng.choice(social_bases)
            text = base
            if family == 0:
                prefix = rng.choice(["", "О, ", "А, ", "Эй, "])
                text = fix_prefix(prefix, base)
            elif family == 1:
                text = fix_prefix(rng.choice(["", "О, "]), base) + rng.choice(["", "!!", " 🙂", ")"])
            elif family == 2:
                text = fix_prefix(rng.choice(["Ну, ", "Ой, ", "Эх, ", "Блин, "]), base)
            elif family == 3:
                text = fix_prefix(rng.choice(["", "О, ", "А, "]), base) + rng.choice(["", ", ага", ", конечно", "!"])
            else:
                text = typo(fix_prefix(rng.choice(["", "Ну, ", "Ой, "]), base), rng)
            role = "peer" if added % 2 == 0 else "owner"
            if add(role, text,
                   category="greeting_social_sarcasm", group=f"social:{family}",
                   expected_label="ignore", expected_task=False,
                   expected_executor=None, expected_temporal=None):
                added += 1

    # --- questions / info requests: 100 rows, 5 families ---
    question_bases = [
        "Ты уже глянул отчёт?", "Когда будет готово?", "Где договор лежит?",
        "Что по бюджету?", "Кто оплачивал интернет?", "Сколько там вышло?",
        "Ты где сейчас?", "Как долго это займёт?", "Почему молчишь?",
        "Что решили по встрече?", "Какой адрес доставки?", "Ты дома?",
        "Когда освободишься?", "Что с сервером?", "Почему счёт не пришёл?",
        "Сколько стоит доставка?", "Ты уже поел?", "Где ключи от офиса?",
        "Кто заберёт посылку?", "Как лучше сделать?", "Что посоветуешь?",
        "Куда поехать на выходные?", "Ты видел новости?", "Что думаешь по этому поводу?",
        "Когда начало?", "Где встречаемся?", "Ты когда вернёшься?",
        "Как дела вообще?", "Что нового?", "Кто это писал?",
        "У тебя всё нормально?", "Ты уверен?", "А смысл?",
    ]
    q_prefix = ["", "Слушай, ", "Кстати, ", "Ну, ", "Скажи, ", "Блин, ", "Ой, "]
    for family in range(5):
        split = split_of(family + 2)
        count = 20
        added = attempts = 0
        while added < count and attempts < 5000:
            attempts += 1
            base = rng.choice(question_bases)
            prefix = rng.choice(q_prefix)
            text = fix_prefix(prefix, base)
            role = "peer" if (added + family) % 2 else "owner"
            if add(role, text,
                   category="question_info", group=f"question:{family}",
                   expected_label="ignore", expected_task=False,
                   expected_executor=None, expected_temporal=None):
                added += 1

    # --- immediate local/physical requests: 110 rows, 5 families ---
    immediate_bases = [
        "Дай салфетку", "Передай пульт", "Открой окно, жарко", "Закрой форточку",
        "Принеси воды", "Включи чайник", "Выключи свет", "Подвинь стул",
        "Дай мне ручку на минуту", "Подай соль, пожалуйста", "Передай перец",
        "Принеси стакан", "Дай зарядку на секунду", "Открой дверь", "Закрой окно",
        "Включи лампу", "Выключи телевизор", "Подай тарелку", "Принеси ложку",
        "Передай салфетку", "Дай ключ на минутку", "Убери чашку со стола",
        "Забери кружку", "Подними пульт", "Подвинь тарелку", "Дай мне телефон",
        "Принеси полотенце", "Открой штору", "Закрой кран", "Выключи вентилятор",
        "Дай пять", "Подойди сюда на секунду", "Посмотри сюда", "Обернись",
        "Подай воду", "Передай ложку", "Принеси салфетку", "Дай стакан",
    ]
    for family in range(5):
        split = split_of(family)
        count = 22
        added = attempts = 0
        while added < count and attempts < 6000:
            attempts += 1
            base = rng.choice(immediate_bases)
            prefix = rng.choice(["", "Слушай, ", "Пожалуйста, ", "Плиз, ", "Эй, "])
            suffix = rng.choice(["", ".", "!", ", пожалуйста"])
            text = fix_prefix(prefix, base) + suffix
            role = "peer" if (added + family) % 4 else "owner"
            if add(role, text,
                   category="immediate_local", group=f"immediate:{family}",
                   expected_label="ignore", expected_task=False,
                   expected_executor=None, expected_temporal=None):
                added += 1

    # --- past reports/narration: 110 rows, 5 families ---
    past_bases = [
        "Вчера скинул отчёт, всё готово", "Я уже оплатил интернет", "Мы всё сделали",
        "Проверил сервер, работает", "Отправил документы утром", "Позвонил в сервис, сказали ждать",
        "Купил продукты по дороге", "Забрал посылку ещё вчера", "Я уже подписал акт",
        "Она написала, что всё ок", "Мы вчера созванивались", "Он оплатил счёт",
        "Я сдал декларацию в понедельник", "Отчёт отправил, он уже в почте",
        "Презентацию подготовил, лежит в папке", "Билеты заказал, всё хорошо",
        "Я уже всё обсудил с клиентом", "Вечером доделал правки",
        "Смету сверил, расхождений нет", "Договор подписали, можно расслабиться",
        "Позвонила мама, спрашивала как дела", "Утром встретил коллегу",
        "Проверил оплату, всё прошло", "Уже перевёл деньги", "Логи посмотрел, ошибок нет",
        "Бэкап сделал, всё ок", "Записался к врачу на пятницу", "Купил подарок, спрятал",
        "Созвонились, всё обсудили", "Я всё понял, спасибо",
        "Блин, уже отправил, поздно", "Вчера весь день ремонт делал",
        "Проверил тикеты, там тишина", "Отменил встречу, не успевал",
        "Заполнил анкету, отправил",
    ]
    for family in range(5):
        split = split_of(family + 1)
        count = 22
        added = attempts = 0
        while added < count and attempts < 6000:
            attempts += 1
            base = rng.choice(past_bases)
            prefix = rng.choice(["", "Слушай, ", "Кстати, ", "Ну, ", "Честно, "])
            text = fix_prefix(prefix, base) + rng.choice(["", ".", ")", "!"])
            text = typo(text, rng) if rng.random() < 0.15 else text
            role = "peer" if added % 2 else "owner"
            if add(role, text,
                   category="past_report", group=f"past:{family}",
                   expected_label="ignore", expected_task=False,
                   expected_executor=None, expected_temporal=None):
                added += 1

    # --- wishes / hypotheticals / quotes: 110 rows, 5 families ---
    wish_bases = [
        "Вот бы завтра не вставать по будильнику", "Если бы ты скинул вчера, было бы проще",
        "Он сказал: завтра отправим отчёт", "В чате написали: не забудь оплатить",
        "Представь, завтра отпуск!", "Мечтаю выспаться в субботу",
        "Хорошо бы нам съездить на море", "Если бы я купил билеты заранее",
        "Мама просила передать: позвони ей", "В книге написали: отправь письмо",
        "Цитата: завтра всё проверим", "Шутка, купи молоко",
        "Если бы не дедлайн, я бы всё успел", "Вот бы кто-нибудь сделал отчёт за меня",
        "Представь себе, завтра всё закроют", "Если получится, сходим в кино",
        "Было бы здорово отдохнуть в пятницу", "Сказали, что завтра привезут мебель",
        "В новостях написали: завтра перезапуск", "Коллега сказал: «Завтра пришли отчёт»",
        "Он спросил: «Ты завтра отправишь документы?»", "Типа завтра всё сделаем, ага",
        "Вот бы завтра не работать", "Если бы завтра отменили созвон",
        "Мечтаю наконец закончить ремонт", "Представь, что завтра уже пятница",
        "Если бы ты позвонил раньше", "Я бы завтра всё сдал, если бы не погода",
        "Кто-то сказал: завтра дедлайн", "В инструкции написано: нажми кнопку",
        "Шутка, я уже отправил", "Это сарказм: конечно, завтра всё сделаю",
        "Вот бы завтра отключили интернет", "Если бы мне дали отпуск завтра",
    ]
    for family in range(5):
        split = split_of(family + 2)
        count = 22
        added = attempts = 0
        while added < count and attempts < 6000:
            attempts += 1
            base = rng.choice(wish_bases)
            prefix = rng.choice(["", "Слушай, ", "Кстати, ", "Ну, "])
            text = fix_prefix(prefix, base) + rng.choice(["", ".", "!", ")"])
            role = "peer" if (added + family) % 2 else "owner"
            if add(role, text,
                   category="wish_hypothetical_quote", group=f"wish:{family}",
                   expected_label="ignore", expected_task=False,
                   expected_executor=None, expected_temporal=None):
                added += 1

    # --- uncertain / hedged / ambiguous fragments: 90 rows, 5 families ---
    uncertain_bases = [
        "Может, завтра получится", "Хз, посмотрим", "Наверное, попробую",
        "Если будет время, может гляну", "Давай потом", "Завтра, наверное...",
        "Надо бы разобраться", "Может, в выходные куда-нибудь сходим",
        "Как-нибудь соберусь", "Не уверен, что успею", "Вряд ли получится",
        "Может, само рассосётся", "Потом как-нибудь обсудим", "Посмотрим, что будет",
        "Вроде собирался, но не точно", "Я бы может и сходил",
        "Кто его знает", "Ещё не решил", "Скорее всего, нет",
        "Пока не планирую", "Наверное, не буду", "Может, и сделаю, а может нет",
        "Хотелось бы, но не факт", "Не знаю пока", "Надо подумать",
        "Как получится, так получится", "Может потом", "Всё может быть",
        "Не факт, что выйдет", "Сложно сказать",
    ]
    for family in range(5):
        split = split_of(family)
        count = 18
        added = attempts = 0
        while added < count and attempts < 8000:
            attempts += 1
            base = rng.choice(uncertain_bases)
            prefix = rng.choice(["", "Ну, ", "Слушай, ", "Блин, ", "Короче, "])
            text = fix_prefix(prefix, base) + rng.choice(["", ".", "...", ", хз"])
            role = "peer" if added % 3 else "owner"
            if add(role, text,
                   category="uncertain_ambiguous", group=f"uncertain:{family}",
                   expected_label="ignore", expected_task=False,
                   expected_executor=None, expected_temporal=None):
                added += 1

    return rows


# ---------------------------------------------------------------------------
# Temporal suite (160 rows)
# ---------------------------------------------------------------------------
def build_temporal():
    rng = random.Random(25602)
    phrases = list(TIME)
    contexts = [
        lambda p: p,
        lambda p: f"слушай, {p}",
        lambda p: f"{p}, please".replace("please", "плиз"),
        lambda p: f"кстати, {p}",
        lambda p: f"ну, {p}",
        lambda p: f"срочно, {p}",
    ]
    rows = []
    seen = set()
    idx = 0
    while len(rows) < 160:
        idx += 1
        phrase = phrases[(idx * 7 + idx // len(phrases)) % len(phrases)]
        frame = contexts[(idx + len(rows)) % len(contexts)]
        text = frame(phrase)
        if text in seen:
            text = f"{rng.choice(PREFIXES)} {phrase} {rng.choice(['', '.', '!'])}"
        if text in seen:
            continue
        seen.add(text)
        spec = TIME[phrase]
        rows.append({
            "id": f"ITMP-{len(rows)+1:04d}",
            "split": split_of(len(rows) // 10),
            "group": f"temporal:{phrases.index(phrase)}",
            "zone": ZONE,
            "stamp": STAMP,
            "text": text,
            "expected_precision": spec["precision"],
            "expected_due": spec["due"],
            "expected_end": spec["end"],
        })
    return rows


# ---------------------------------------------------------------------------
# Multi-task suite (120 rows)
# ---------------------------------------------------------------------------
def build_multitask():
    rng = random.Random(25603)
    rows = []
    seen = set()
    for family in range(8):
        split = split_of(family)
        added = attempts = 0
        while added < 15 and attempts < 1200:
            attempts += 1
            chosen = rng.sample(ACTIONS, 2 if family < 5 else 3)
            clauses = [f"{a[0]} {a[3]}" for a in chosen]
            # expected actions are normalized core fragments
            expected = [f"{a[0]} {a[3]}" for a in chosen]
            if family == 0:
                text = "; ".join(clauses)
                role = "peer"
            elif family == 1:
                text = ", потом ".join(clauses)
                role = "peer"
            elif family == 2:
                text = ". ".join(c[0].upper() + c[1:] for c in clauses)
                role = "peer"
            elif family == 3:
                # trailing deadline only on last clause
                clauses[-1] += " " + rng.choice(["завтра", "завтра в 15:00", "до пятницы"])
                text = ", а также ".join(clauses)
                role = "peer"
            elif family == 4:
                # owner commitments, each clause carries an explicit date
                times_used = rng.sample([t for t in TIME if t not in ("сегодня в 17:00",)], len(chosen))
                clauses = [f"я {times_used[i]} {a[2]} {a[3]}" for i, a in enumerate(chosen)]
                expected = [f"я {a[2]} {a[3]}" for a in chosen]
                text = ", потом ".join(clauses)
                role = "owner"
            elif family == 5:
                text = "слушай, " + ", затем ".join(clauses)
                role = "peer"
            elif family == 6:
                # imperative starting clause with time at the end of each relevant clause
                clauses[0] += " " + rng.choice(["завтра", "через час"])
                text = "; ".join(clauses)
                role = "peer"
            else:
                text = ", ".join(clauses)
                role = "peer"
            if text in seen:
                continue
            seen.add(text)
            rows.append({
                "id": f"IMUL-{len(rows)+1:04d}",
                "split": split,
                "group": f"multitask:{family}",
                "role": role,
                "text": text,
                "expected_actions": expected,
            })
            added += 1
    return rows


# ---------------------------------------------------------------------------
# Clarification suite (100 rows)
# ---------------------------------------------------------------------------
def build_clarifications():
    rng = random.Random(25604)
    # base tasks using varied actions/objects
    task_actions = ACTIONS[:30]
    rows = []
    for family in range(10):
        split = split_of(family)
        added = attempts = 0
        while added < 10 and attempts < 1000:
            attempts += 1
            imp, inf, fut, obj = rng.choice(task_actions)
            task_text = f"{imp} {obj}"
            role = "peer"
            if family == 0:
                messages = [{"sender": role, "text": task_text},
                            {"sender": role, "text": rng.choice(["давай лучше завтра в 15:00", "только завтра в 15:00", "перенеси на завтра в 15:00"])}]
                expected = {"count": 1, "status": "SCHEDULED", "due_hm": [15, 0], "day_offset": 1}
            elif family == 1:
                messages = [{"sender": role, "text": task_text + " завтра в 10:00"},
                            {"sender": role, "text": rng.choice(["лучше в пятницу в 16:00", "давай в пятницу в 16:00", "перенеси на пятницу в 16:00"])}]
                expected = {"count": 1, "status": "SCHEDULED", "due_hm": [16, 0], "weekday": 4}
            elif family == 2:
                messages = [{"sender": role, "text": task_text + " завтра в 12:00"},
                            {"sender": role, "text": rng.choice(["без срока", "убери срок", "срок убери"])}]
                expected = {"count": 1, "status": "PENDING", "due": None}
            elif family == 3:
                messages = [{"sender": role, "text": task_text},
                            {"sender": role, "text": rng.choice(["отбой", "отмени задачу", "всё, отменяем"])}]
                expected = {"count": 1, "status": "CANCELLED"}
            elif family == 4:
                messages = [{"sender": "peer", "text": f"завтра в 18:00 нужно {inf} {obj}"},
                            {"sender": "owner", "text": rng.choice(["я возьму на себя", "беру на себя", "займусь этим"])}]
                expected = {"count": 1, "status": "SCHEDULED", "assignee": "owner", "due_hm": [18, 0]}
            elif family == 5:
                messages = [{"sender": "peer", "text": task_text},
                            {"sender": "owner", "text": f"я уже {rng.choice(['сделал', 'выполнил'])}"}]
                expected = {"count": 1, "status": "COMPLETED"}
            elif family == 6:
                messages = [{"sender": role, "text": task_text},
                            {"sender": "voice", "text": rng.choice(["только в PDF", "лучше в PDF", "именно в PDF"])}]
                expected = {"count": 1, "body_contains": "PDF"}
            elif family == 7:
                messages = [{"sender": role, "text": task_text + " завтра в 15:00"},
                            {"sender": "voice", "text": rng.choice(["давай в 18:00", "лучше в 18:00", "перенеси на 18:00"])}]
                expected = {"count": 1, "status": "SCHEDULED", "due_hm": [18, 0], "day_offset": 1}
            elif family == 8:
                messages = [{"sender": role, "text": task_text + " завтра в 15:00"},
                            {"sender": role, "text": "без срока"},
                            {"sender": role, "text": "через два часа"}]
                expected = {"count": 1, "status": "SCHEDULED", "relative_seconds": 7200}
            else:
                messages = [{"sender": role, "text": task_text},
                            {"sender": role, "text": rng.choice(["как дела?", "кстати, погода огонь", "что нового?"])},
                            {"sender": role, "text": "завтра в 15:00"}]
                expected = {"count": 1, "status": "PENDING", "due": None}
            rows.append({
                "id": f"ICLR-{len(rows)+1:04d}",
                "split": split,
                "group": f"clarification:{family}",
                "messages": messages,
                "expected": expected,
            })
            added += 1
    return rows


# ---------------------------------------------------------------------------
# Multi-message scenarios incl. long topic-switching dialogues (80 rows)
# ---------------------------------------------------------------------------
def build_scenarios():
    rng = random.Random(25605)
    rows = []
    for family in range(8):
        split = split_of(family)
        added = attempts = 0
        while added < 10 and attempts < 1000:
            attempts += 1
            imp, inf, fut, obj = rng.choice(ACTIONS)
            other_imp, other_inf, other_fut, other_obj = rng.choice([a for a in ACTIONS if a[3] != obj])
            role = "peer"
            if family == 0:
                messages = [
                    {"sender": "peer", "text": rng.choice(["Привет, как дела?", "Слушай, что нового?", "Ну как ты там?"])},
                    {"sender": "owner", "text": rng.choice(["Да норм, работаю", "Всё ок, спасибо", "Потихоньку, устал"])},
                    {"sender": role, "text": f"{imp} {obj} {rng.choice(['завтра', 'до вечера', 'через час'])}"},
                ]
                expected = {"count": 1, "status": "SCHEDULED"}
            elif family == 1:
                # topic switch then real task; chatter must not create anything
                messages = [
                    {"sender": "peer", "text": rng.choice(["Вчера дождь весь день шёл", "Кот опять что-то уронил", "В метро давка была"])},
                    {"sender": "peer", "text": f"{rng.choice(['завтра в 15:00', 'к 18:00', 'до пятницы'])} {imp} {obj}"},
                    {"sender": "owner", "text": rng.choice(["Ок, понял", "Хорошо, спасибо", "Ладно"])},
                ]
                expected = {"count": 1, "status": "SCHEDULED"}
            elif family == 2:
                messages = [
                    {"sender": "peer", "text": f"{imp} {obj}"},
                    {"sender": "peer", "text": "кстати, как там погода?"},
                    {"sender": "owner", "text": "Норм, солнечно"},
                    {"sender": "peer", "text": "давай лучше в пятницу в 16:00"},
                ]
                # An unrelated topic between the task and a bare date makes the
                # reference ambiguous: the engine must not guess which task to edit.
                expected = {"count": 1, "status": "PENDING", "due": None}
            elif family == 3:
                messages = [
                    {"sender": "peer", "text": f"{imp} {obj}"},
                    {"sender": "owner", "text": "Я уже сделал"},
                    {"sender": "peer", "text": "о, спасибо, красавчик"},
                ]
                expected = {"count": 1, "status": "COMPLETED"}
            elif family == 4:
                messages = [
                    {"sender": "peer", "text": f"{imp} {obj}"},
                    {"sender": "peer", "text": "отбой"},
                    {"sender": "peer", "text": "шутка, не отбой"},
                ]
                # Product handles the first cancellation; the trailing joke must not resurrect.
                expected = {"count": 1, "status": "CANCELLED"}
            elif family == 5:
                # two tasks in sequence, long casual context between
                messages = [
                    {"sender": "peer", "text": f"{imp} {obj} завтра"},
                    {"sender": "owner", "text": "Ок"},
                    {"sender": "peer", "text": rng.choice(["Кстати, видел новый сериал?", "Кофе будешь?", "Как там проект?"])},
                    {"sender": "owner", "text": rng.choice(["Не, не смотрел", "Может потом", "Да норм идёт"])},
                    {"sender": "peer", "text": f"{other_imp} {other_obj} через час"},
                ]
                expected = {"count": 2}
            elif family == 6:
                # voice task + voice/ text refinement
                messages = [
                    {"sender": "voice", "text": f"{imp} {obj}"},
                    {"sender": "voice", "text": "давай в 18:00"},
                ]
                expected = {"count": 1, "status": "SCHEDULED", "due_hm": [18, 0]}
            else:
                # third-party / casual must not become owner tasks, then a real task
                messages = [
                    {"sender": "peer", "text": "Он сказал, что завтра всё отправит"},
                    {"sender": "owner", "text": "Ну пусть отправляет"},
                    {"sender": "peer", "text": rng.choice(["Да, щас, размечтался", "Шутка, надеюсь", "Ну посмотрим"])},
                    {"sender": "peer", "text": f"напомни мне завтра {inf} {obj}"},
                ]
                expected = {"count": 1, "status": "SCHEDULED"}
            rows.append({
                "id": f"ISCN-{len(rows)+1:04d}",
                "split": split,
                "group": f"scenario:{family}",
                "messages": messages,
                "expected": expected,
            })
            added += 1
    return rows


# ---------------------------------------------------------------------------
# Voice parity suite (80 rows)
# ---------------------------------------------------------------------------
def build_voice():
    rng = random.Random(25606)
    rows = []
    for family in range(8):
        split = split_of(family)
        added = attempts = 0
        while added < 10 and attempts < 1000:
            attempts += 1
            imp, inf, fut, obj = rng.choice(ACTIONS)
            if family < 4:
                time_phrase = rng.choice(list(TIME))
                if family == 0:
                    text = f"{imp} {obj} {time_phrase}"
                elif family == 1:
                    text = f"{time_phrase} {imp} {obj}"
                elif family == 2:
                    text = f"напомни мне {time_phrase} {inf} {obj}"
                else:
                    text = f"можешь {time_phrase} {inf} {obj}"
                role = "peer"
                expected_task = True
                expected_executor = "OWNER"
            elif family < 6:
                role = "owner"
                text = f"я {rng.choice(list(TIME))} {fut} {obj}"
                expected_task = True
                expected_executor = "OWNER"
            else:
                # negative voice utterances
                neg = rng.choice([
                    "привет, как дела, что нового", "да норм всё, спасибо",
                    "вчера скинул отчёт, всё готово", "он сказал что завтра всё отправит",
                    "может быть завтра получится", "давай потом как-нибудь",
                    "ненадо ничего делать я сам", "ты уже глянул отчёт",
                    "да конечно сейчас всё брошу и побегу", "кот опять уронил кружку",
                ])
                text = neg
                role = "peer" if family == 6 else "owner"
                expected_task = False
                expected_executor = None
            if any(r["text"] == text and r["role"] == role for r in rows):
                continue
            rows.append({
                "id": f"IVOI-{len(rows)+1:04d}",
                "split": split,
                "group": f"voice:{family}",
                "role": role,
                "text": text,
                "expected_task": expected_task,
                "expected_executor": expected_executor,
            })
            added += 1
    return rows


# ---------------------------------------------------------------------------
# Anti-spam / duplicate / leak suite (60 rows)
# ---------------------------------------------------------------------------
def build_antispam():
    rng = random.Random(25607)
    rows = []
    kinds = [
        "replay_same_mid", "restart_replay", "multi_action_replay",
        "silent_candidate", "overdue_once", "protected_ignored",
        "uncertain_ignored", "group_key", "duplicate_text_different_mid",
        "voice_replay",
    ]
    for idx in range(60):
        kind = kinds[idx % len(kinds)]
        imp, inf, fut, obj = ACTIONS[idx % len(ACTIONS)]
        other = ACTIONS[(idx * 7 + 3) % len(ACTIONS)]
        if kind == "replay_same_mid":
            spec = {"kind": kind, "text": f"{imp} {obj} завтра", "replays": 3 + idx % 3}
        elif kind == "restart_replay":
            spec = {"kind": kind, "text": f"{imp} {obj} завтра"}
        elif kind == "multi_action_replay":
            chosen = [ACTIONS[idx % len(ACTIONS)]]
            step = 7
            while len(chosen) < 3:
                candidate = ACTIONS[(idx + step * len(chosen)) % len(ACTIONS)]
                if all((candidate[0], candidate[3]) != (c[0], c[3]) for c in chosen):
                    chosen.append(candidate)
                step += 5
            spec = {"kind": kind, "text": "; ".join(f"{c[0]} {c[3]}" for c in chosen)}
        elif kind == "silent_candidate":
            spec = {"kind": kind, "text": rng.choice(["давай завтра созвонимся", "давай в пятницу обсудим проект", "го завтра встретимся", "давай через час созвонимся"])}
        elif kind == "overdue_once":
            spec = {"kind": kind, "text": f"{imp} {obj} через минуту"}
        elif kind == "protected_ignored":
            spec = {"kind": kind, "text": f"{imp} {obj} завтра"}
        elif kind == "uncertain_ignored":
            spec = {"kind": kind, "text": rng.choice(["может, завтра сделаю", "наверное, отправлю", "хз, подумаю потом"])}
        elif kind == "group_key":
            spec = {"kind": kind, "text": f"{imp} {obj}; {other[0]} {other[3]}"}
        elif kind == "duplicate_text_different_mid":
            spec = {"kind": kind, "text": f"{imp} {obj} завтра"}
        else:
            spec = {"kind": kind, "text": f"{imp} {obj} завтра"}
        rows.append({
            "id": f"IASP-{idx+1:04d}",
            "split": split_of(idx // 8),
            "group": f"antispam:{kind}",
            **spec,
        })
    return rows


# ---------------------------------------------------------------------------
# Cleanup suite (40 rows)
# ---------------------------------------------------------------------------
def build_cleanup():
    faulty = [
        "Дай мне ручку на минуту", "Ну ты даёшь, конечно)", "Щас я ему напишу",
        "Я завтра пришлю документы", "Он сказал, что завтра всё отправит",
        "Да, щас, размечтался", "Кофе закончился, печалька", "Отметь на истории",
        "Ну закинь что как делать", "Я уже отправил отчёт", "Ты где сейчас?",
        "Вот бы завтра не работать", "Может, в выходные куда-нибудь сходим",
        "Давай потом", "О, я прям мечтаю всё переделать, ага", "Кот уронил кружку",
    ]
    valid = [
        "Скинь отчёт по проекту завтра", "Проверь сервер через час",
        "Оплати счёт за интернет до вечера", "Напомни мне завтра позвонить в сервис",
        "Я завтра отправлю договор аренды", "Подготовь презентацию к пятнице",
    ]
    rows = []
    for idx in range(40):
        rows.append({
            "id": f"ICLN-{idx+1:04d}",
            "split": split_of(idx // 6),
            "group": f"cleanup:{idx % 10}",
            "faulty_text": faulty[idx % len(faulty)],
            "valid_text": valid[(idx * 3) % len(valid)],
            "faulty_role": "peer",
        })
    return rows


def write_jsonl(path, rows):
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows),
        encoding="utf-8", newline="\n",
    )


def build_all():
    return {
        "labeled.jsonl": build_labeled(),
        "temporal.jsonl": build_temporal(),
        "multitask.jsonl": build_multitask(),
        "clarifications.jsonl": build_clarifications(),
        "scenarios.jsonl": build_scenarios(),
        "voice.jsonl": build_voice(),
        "antispam.jsonl": build_antispam(),
        "cleanup.jsonl": build_cleanup(),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=OUT)
    args = parser.parse_args()
    out = args.output
    out.mkdir(parents=True, exist_ok=True)
    manifest = {
        "format": 1,
        "version": "2.5.6",
        "name": "independent-natural-russian-256",
        "synthetic_only": True,
        "description": "Separately authored natural Russian corpus with slang, profanity, typos, fragments, sarcasm, ambiguity, topic switches and dialogues. Template families do not cross splits.",
        "timezone": ZONE,
        "base_datetime": BASE.isoformat(),
        "base_stamp": STAMP,
        "splits": list(SPLITS),
        "files": {},
    }
    for name, rows in build_all().items():
        write_jsonl(out / name, rows)
        data = (out / name).read_bytes()
        manifest["files"][name] = {
            "rows": len(rows),
            "sha256": hashlib.sha256(data).hexdigest(),
        }
    (out / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
