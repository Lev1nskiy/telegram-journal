"""Fresh final natural-Russian holdout for Reminders 2.5.6 RC.

Authored after the defect-fix cycle and kept separate from qa/corpus256 and
qa/corpus256_independent (fresh base date, vocabulary, actions and recipe
families).  Synthetic invented data only.  The generator rejects any normalized
phrase already present in the earlier corpora.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
import argparse
import hashlib
import json
import random
import re
import unicodedata

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "qa" / "corpus256_final"
SPLITS = ("development", "calibration", "validation", "held-out")
ZONE = "Europe/Moscow"
TZ = ZoneInfo(ZONE)
BASE = datetime(2027, 6, 9, 9, 30, 0, tzinfo=TZ)  # Wednesday
STAMP = int(BASE.timestamp())


def ts(days, hour, minute=0):
    return int((BASE + timedelta(days=days)).replace(hour=hour, minute=minute, second=0, microsecond=0).timestamp())


def tspec(precision, due, end=None):
    return {"precision": precision, "due": due, "end": end}


TIME = {
    "завтра": tspec("day", ts(1, 9), ts(1, 21)),
    "послезавтра": tspec("day", ts(2, 9), ts(2, 21)),
    "в пятницу": tspec("day", ts(2, 9), ts(2, 21)),
    "к пятнице": tspec("day", ts(2, 9), ts(2, 21)),
    "до пятницы": tspec("day", ts(2, 9), ts(2, 21)),
    "в понедельник": tspec("day", ts(5, 9), ts(5, 21)),
    "на следующей неделе": tspec("day", ts(5, 9), ts(11, 21)),
    "до конца недели": tspec("day", ts(4, 9), ts(4, 21)),
    "на выходных": tspec("day", ts(3, 9), ts(4, 21)),
    "завтра в 11:30": tspec("exact", ts(1, 11, 30), None),
    "сегодня в 16:00": tspec("exact", ts(0, 16), None),
    "в пятницу в 11:00": tspec("exact", ts(2, 11), None),
    "к 17:00": tspec("deadline", ts(0, 17), None),
    "до 13:00": tspec("deadline", ts(0, 13), None),
    "к семи вечера": tspec("deadline", ts(0, 19), None),
    "завтра к пяти вечера": tspec("deadline", ts(1, 17), None),
    "через 20 минут": tspec("exact", STAMP + 1200, None),
    "через час": tspec("exact", STAMP + 3600, None),
    "через три часа": tspec("exact", STAMP + 10800, None),
    "часа через три": tspec("approximate", STAMP + 10800, None),
    "через пару часов": tspec("approximate", STAMP + 7200, None),
    "в течение часа": tspec("approximate", STAMP + 3600, None),
    "до обеда": tspec("approximate", ts(0, 12), ts(0, 12)),
    "завтра до обеда": tspec("approximate", ts(1, 12), ts(1, 12)),
    "завтра утром": tspec("approximate", ts(1, 9), ts(1, 12)),
    "сегодня вечером": tspec("approximate", ts(0, 18), ts(0, 21)),
    "до вечера": tspec("deadline", ts(0, 18), None),
    "завтра с утра": tspec("approximate", ts(1, 9), ts(1, 12)),
    "до конца дня": tspec("approximate", ts(0, 23), ts(0, 23)),
    "в течение дня": tspec("approximate", STAMP + 86400, None),
    "20 июня": tspec("day", ts(11, 9), ts(11, 21)),
}

ACTIONS = [
    ("скинь", "скинуть", "скину", "смету за май"),
    ("отправь", "отправить", "отправлю", "коммерческое предложение"),
    ("проверь", "проверить", "проверю", "резервные копии"),
    ("оплати", "оплатить", "оплачу", "счёт за воду"),
    ("позвони", "позвонить", "позвоню", "в страховую"),
    ("напиши", "написать", "напишу", "руководителю"),
    ("подпиши", "подписать", "подпишу", "договор подряда"),
    ("забери", "забрать", "заберу", "билеты из кассы"),
    ("купи", "купить", "куплю", "корм для кота"),
    ("закажи", "заказать", "закажу", "новые визитки"),
    ("подготовь", "подготовить", "подготовлю", "сводку за квартал"),
    ("исправь", "исправить", "исправлю", "вёрстку письма"),
    ("собери", "собрать", "соберу", "данные для отчёта"),
    ("загрузи", "загрузить", "загружу", "акт сверки"),
    ("обнови", "обновить", "обновлю", "контакты в базе"),
    ("продли", "продлить", "продлю", "аренду домена"),
    ("сверь", "сверить", "сверю", "платежи за месяц"),
    ("вышли", "выслать", "вышлю", "приглашение"),
    ("пришли", "прислать", "пришлю", "подтверждение брони"),
    ("запиши", "записать", "запишу", "сотрудника на обучение"),
    ("забронируй", "забронировать", "забронирую", "переговорную"),
    ("оформи", "оформить", "оформлю", "пропуск"),
    ("переведи", "перевести", "переведу", "остаток оплаты"),
    ("сдай", "сдать", "сдам", "отчёт в налоговую"),
    ("разберись", "разобраться", "разберусь", "с претензией"),
    ("согласуй", "согласовать", "согласую", "смету с заказчиком"),
    ("сделай", "сделать", "сделаю", "выгрузку данных"),
    ("распечатай", "распечатать", "распечатаю", "накладные"),
    ("заполни", "заполнить", "заполню", "форму заказа"),
    ("отвези", "отвезти", "отвезу", "коробки в офис"),
    ("почини", "починить", "починю", "замок"),
    ("замени", "заменить", "заменю", "лампочку"),
    ("выясни", "выяснить", "выясню", "условия гарантии"),
    ("уточни", "уточнить", "уточню", "дату доставки"),
    ("посмотри", "посмотреть", "посмотрю", "заявку"),
    ("найди", "найти", "найду", "договор от прошлого месяца"),
    ("сохрани", "сохранить", "сохраню", "итоговую версию"),
    ("отправь", "отправить", "отправлю", "согласованный план"),
    ("скинь", "скинуть", "скину", "фото чека"),
    ("проверь", "проверить", "проверю", "баланс"),
    ("оплати", "оплатить", "оплачу", "проездной"),
    ("позвони", "позвонить", "позвоню", "курьеру"),
    ("купи", "купить", "куплю", "цветы"),
    ("забери", "забрать", "заберу", "заказ из пункта выдачи"),
    ("подготовь", "подготовить", "подготовлю", "письмо клиенту"),
    ("отправь", "отправить", "отправлю", "заполненную анкету"),
    ("сделай", "сделать", "сделаю", "скриншоты"),
    ("напиши", "написать", "напишу", "объявление"),
    ("проверь", "проверить", "проверю", "доступность сайта"),
    ("обнови", "обновить", "обновлю", "прайс"),
    ("разбери", "разобрать", "разберу", "входящие"),
    ("закажи", "заказать", "закажу", "канцтовары"),
    ("оплати", "оплатить", "оплачу", "интернет"),
    ("отправь", "отправить", "отправлю", "копии документов"),
]

PREFIXES = ["", "Слушай, ", "Слышь, ", "Короче, ", "Ну, ", "Блин, ", "Бля, ", "Плиз, ", "Кстати, ", "Срочно: ", "Ладно, ", "Так, ", "Просто, "]
SUFFIXES = ["", ", плиз", ", пж", ", пожалуйста", "!", ", срочно", ", спасибо заранее"]
SAFE_TYPOS = {
    "пожалуйста": ["пажаста", "пожалуста"],
    "короче": ["крч", "кароче"],
    "сейчас": ["щас"],
    "вообще": ["ваще"],
    "спасибо": ["спс"],
    "что": ["че"],
    "блин": ["блин)"],
    "слушай": ["слуш"],
}


def norm_key(text):
    text = unicodedata.normalize("NFKC", text or "").lower().replace("ё", "е")
    return " ".join(re.sub(r"[^а-яa-z0-9]+", " ", text).split())


def prior_phrases():
    values = set()
    for folder in (ROOT / "qa" / "corpus256", ROOT / "qa" / "corpus256_independent"):
        path = folder / "labeled.jsonl"
        if path.exists():
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    values.add(norm_key(json.loads(line).get("text", "")))
    return values


def split_of(index):
    return SPLITS[index % len(SPLITS)]


def fix_prefix(prefix, base):
    return prefix + base[:1].lower() + base[1:] if prefix else base


def typo(text, rng):
    if rng.random() > 0.4:
        return text
    for word, options in SAFE_TYPOS.items():
        if word in text and rng.random() < 0.5:
            text = text.replace(word, rng.choice(options))
    return text


def decorate(rng, core, *, prefix_pool=None, suffix_pool=None, typos=False):
    prefix = rng.choice(prefix_pool) if prefix_pool is not None else rng.choice(PREFIXES)
    suffix = rng.choice(suffix_pool) if suffix_pool is not None else rng.choice(SUFFIXES)
    value = prefix + core + suffix
    return typo(value, rng) if typos else value


class Rows:
    def __init__(self, legacy):
        self.rows = []
        self.seen = set()
        self.legacy = legacy

    def add(self, split, role, text, **fields):
        normalized = norm_key(text)
        if not normalized or normalized in self.seen or normalized in self.legacy:
            return False
        self.seen.add(normalized)
        self.rows.append({
            "id": f"FIN-{len(self.rows) + 1:04d}", "split": split, "role": role,
            "text": text, "group": fields.pop("group"), **fields,
        })
        return True


def build_labeled():
    rng = random.Random(256909)
    out = Rows(prior_phrases())
    time_keys = list(TIME)
    times_short = ["завтра", "послезавтра", "в пятницу", "к пятнице", "до пятницы", "через час", "через три часа", "до вечера", "завтра в 11:30", "в пятницу в 11:00", "к 17:00", "завтра утром", "сегодня вечером", "на следующей неделе"]

    # deferred_task: 10 families × 30 = 300
    for family in range(10):
        split = split_of(family)
        added = attempts = 0
        while added < 30 and attempts < 8000:
            attempts += 1
            imp, inf, fut, obj = rng.choice(ACTIONS)
            time_phrase = rng.choice(time_keys)
            if family == 0:
                core = f"{time_phrase} {imp} {obj}"
            elif family == 1:
                core = f"{imp} {obj} {time_phrase}"
            elif family == 2:
                core = f"не забудь {time_phrase} {inf} {obj}"
            elif family == 3:
                core = f"напомни мне {time_phrase} {inf} {obj}"
            elif family == 4:
                core = f"можешь {time_phrase} {inf} {obj}?"
            elif family == 5:
                core = f"сможешь {inf} {obj} {time_phrase}?"
            elif family == 6:
                core = f"пожалуйста, {time_phrase} не забудь {inf} {obj}"
            elif family == 7:
                core = f"{time_phrase} {imp} {obj}, хорошо?"
            elif family == 8:
                core = f"слушай, {time_phrase} {imp} {obj}, ага?"
            else:
                core = f"плиз, {time_phrase} {imp} {obj}"
            suffix_pool = ["", ", плиз", "!", ", срочно"] if core.endswith("?") else None
            text = decorate(rng, core, suffix_pool=suffix_pool)
            if out.add(split, "peer", text, group=f"final_deferred:{family}",
                       category="deferred_task", expected_label="task", expected_task=True,
                       expected_executor="OWNER", expected_temporal=TIME[time_phrase]):
                added += 1

    # request_task: 4 families × 25 = 100
    soft_frames = [
        lambda imp, inf, obj: f"как освободишься, {imp} {obj}",
        lambda imp, inf, obj: f"когда будешь свободен, {imp} {obj}",
        lambda imp, inf, obj: f"как будет минутка, {imp} {obj}",
        lambda imp, inf, obj: f"если сможешь, {imp} {obj}",
    ]
    for family in range(4):
        split = split_of(family + 1)
        added = attempts = 0
        while added < 25 and attempts < 8000:
            attempts += 1
            imp, inf, _, obj = rng.choice(ACTIONS)
            text = decorate(rng, soft_frames[family](imp, inf, obj),
                            suffix_pool=["", ", плиз", ", пожалуйста", "!"])
            if out.add(split, "peer", text, group=f"final_request:{family}",
                       category="request_task", expected_label="task", expected_task=True,
                       expected_executor="OWNER", expected_temporal=None):
                added += 1

    # owner_commitment: 6 families × 20 = 120
    owner_frames = [
        lambda t, f, inf, o: f"я {t} {f} {o}",
        lambda t, f, inf, o: f"{t} я {f} {o}, обещаю",
        lambda t, f, inf, o: f"я не забуду {t} {inf} {o}",
        lambda t, f, inf, o: f"мне {t} надо не забыть {inf} {o}",
        lambda t, f, inf, o: f"я {t} точно {f} {o}",
        lambda t, f, inf, o: f"{t} обязательно {f} {o}",
    ]
    for family in range(6):
        split = split_of(family + 2)
        added = attempts = 0
        while added < 20 and attempts < 8000:
            attempts += 1
            imp, inf, fut, obj = rng.choice(ACTIONS)
            time_phrase = rng.choice(times_short + ["завтра до обеда", "завтра с утра", "через 20 минут", "часа через три", "в течение часа"])
            text = owner_frames[family](time_phrase, fut, inf, obj) + rng.choice(["", ".", "!", ", честно"])
            if out.add(split, "owner", text, group=f"final_owner:{family}",
                       category="owner_commitment", expected_label="task", expected_task=True,
                       expected_executor="OWNER", expected_temporal=TIME[time_phrase]):
                added += 1

    # counterpart_negative: 5 families × 20 = 100
    for family in range(5):
        split = split_of(family)
        added = attempts = 0
        while added < 20 and attempts < 8000:
            attempts += 1
            imp, inf, fut, obj = rng.choice(ACTIONS)
            time_phrase = rng.choice(times_short)
            if family in (0, 1, 2):
                cores = [
                    f"{time_phrase} {imp} {obj}",
                    f"сможешь {time_phrase} {inf} {obj}?",
                    f"ты {time_phrase} {imp} {obj}, хорошо?",
                ]
                core = cores[family]
                text = decorate(rng, core, prefix_pool=["", "Слушай, ", "Плиз, ", "Срочно: "],
                                suffix_pool=["", ", пожалуйста", "!"])
                role = "owner"
            else:
                cores = [
                    f"я {time_phrase} {fut} {obj}",
                    f"{time_phrase} я сам {fut} {obj}",
                ]
                core = cores[family - 3]
                text = decorate(rng, core, prefix_pool=["", "Слушай, ", "Кстати, ", "Ну, "],
                                suffix_pool=["", ".", "!"])
                role = "peer"
            if out.add(split, role, text, group=f"final_counterpart:{family}",
                       category="counterpart_negative", expected_label="ignore", expected_task=False,
                       expected_executor="COUNTERPART", expected_temporal=None):
                added += 1

    # third_party_negative: 4 families × 20 = 80
    third_people = [
        ("он", "должен", "сам", "говорит"), ("она", "должна", "сама", "говорит"),
        ("они", "должны", "сами", "говорят"), ("Петя", "должен", "сам", "говорит"),
        ("Вася", "собирается", "сам", "говорит"), ("он", "обещал", "сам", "говорит"),
        ("она", "обещала", "сама", "говорит"),
    ]
    for family in range(4):
        split = split_of(family + 1)
        added = attempts = 0
        while added < 20 and attempts < 8000:
            attempts += 1
            imp, inf, fut, obj = rng.choice(ACTIONS)
            person, modal, reflexive, says = rng.choice(third_people)
            time_phrase = rng.choice(["завтра", "в пятницу", "сегодня вечером", "через час", "до вечера"])
            if family == 0:
                core = f"{person} {modal} {inf} {obj} {time_phrase}"
            elif family == 1:
                core = f"{time_phrase} {person} {modal} {inf} {obj}"
            elif family == 2:
                core = f"{person} {says}, что {modal} {inf} {obj}"
            else:
                core = f"{person} {time_phrase} {reflexive} {modal} {inf} {obj}"
            text = decorate(rng, core, prefix_pool=["", "Кстати, ", "Слушай, ", "Блин, "],
                            suffix_pool=["", ".", "!"])
            if out.add(split, "peer", text, group=f"final_third:{family}",
                       category="third_party_negative", expected_label="ignore", expected_task=False,
                       expected_executor="THIRD_PARTY", expected_temporal=None):
                added += 1

    # joint_defer: 4 families × 15 = 60
    joint_actions = [
        ("созвонимся", "созвониться"), ("встретимся", "встретиться"),
        ("обсудим отпуск", "обсудить отпуск"), ("сходим в театр", "сходить в театр"),
        ("закажем доставку", "заказать доставку"), ("проверим бюджет", "проверить бюджет"),
        ("подготовим план", "подготовить план"), ("выберем обои", "выбрать обои"),
    ]
    joint_times = ["завтра", "в пятницу", "послезавтра", "завтра в 11:30", "сегодня вечером", "через час"]
    for family in range(4):
        split = split_of(family + 2)
        added = attempts = 0
        while added < 15 and attempts < 8000:
            attempts += 1
            fuzzy, _inf = rng.choice(joint_actions)
            time_phrase = rng.choice(joint_times)
            if family == 0:
                core = f"давай {time_phrase} {fuzzy}"
            elif family == 1:
                core = f"давай {fuzzy} {time_phrase}"
            elif family == 2:
                core = f"го {time_phrase} {fuzzy}"
            else:
                core = f"мы с тобой {time_phrase} {fuzzy}"
            text = decorate(rng, core, prefix_pool=["", "Слушай, ", "Ну, ", "Короче, "],
                            suffix_pool=["", "?", ".", "!"])
            if out.add(split, "peer", text, group=f"final_joint:{family}",
                       category="joint_defer", expected_label="defer", expected_task=False,
                       expected_executor="JOINT", expected_temporal=None):
                added += 1

    # casual_negative: 6 families × 20 = 120
    casual_bases = [
        "В парке сегодня людно", "Кофе остыл, пока читал новости", "Соседский пёс лает весь вечер",
        "Вчера засиделся за сериалом", "На кухне опять пахнет пирогом", "В автобусе было душно",
        "Куртка промокла под дождём", "На даче выросли огурцы", "Холодильник странно гудит",
        "Кроссовки жмут после прогулки", "В кафе вкусный лимонад", "Опять не выспался",
        "На работе выключили кондиционер", "Кот занял весь стул", "В выходные обещают тепло",
        "Люблю гулять вечером", "Телефон опять тормозит", "Нашёл старую фотографию",
        "Пирожки давно съели", "В комнате слишком яркий свет", "Соседка поливает цветы",
        "Дорога домой заняла час", "Наконец-то выходной", "Птицы с утра громко поют",
        "В магазине снова скидки", "Было бы неплохо отдохнуть у озера", "Суп получился острым",
        "Фильм оказался скучным", "Опять забыл зонт", "Ветер стучит в окно",
        "В кассе не было сдачи", "Концерт длился два часа", "На улице тихо и тепло",
        "Выпил чай с лимоном", "Сосед сверлит стену", "Купили новый стул",
        "На балконе цветёт герань", "Поезд пришёл по расписанию", "В подъезде починили лифт",
        "Хочется просто полежать", "Сделали ремонт на кухне", "Рыба в аквариуме плавает кругами",
        "Такой насыщенный день выдался", "Рюкзак оказался тяжёлым", "В парке открыли фонтан",
        "Мороженое быстро растаяло", "Вечером обещают грозу", "Будильник зазвонил слишком рано",
        "Вчера видел красивый закат",
    ]
    for family in range(6):
        split = split_of(family)
        added = attempts = 0
        while added < 20 and attempts < 12000:
            attempts += 1
            base = rng.choice(casual_bases)
            prefix = rng.choice(["", "Ну, ", "Слушай, ", "Короче, ", "Блин, ", "Ой, ", "Так, "])
            text = fix_prefix(prefix, base) + rng.choice(["", ".", ")", " 🙂", ", в общем"])
            text = typo(text, rng) if rng.random() < 0.2 else text
            role = "peer" if (added + family) % 3 else "owner"
            if out.add(split, role, text, group=f"final_casual:{family}",
                       category="casual_negative", expected_label="ignore", expected_task=False,
                       expected_executor=None, expected_temporal=None):
                added += 1

    # greeting_social_sarcasm: 5 families × 20 = 100
    social_bases = [
        "Приветствую, как настроение?", "Доброго утра и хорошего дня", "Добрый вечер, приятного отдыха",
        "Спасибо за поддержку", "С наступающим праздником", "Успехов на собеседовании",
        "Как ты сегодня?", "Сколько лет, сколько зим!", "Сладких снов",
        "Отличных выходных", "Не грусти, всё наладится", "Ты супер, спасибо",
        "Ого, здорово получилось", "Да ну, не может быть?",
        "О да, конечно, я прямо мечтаю всё переделать сегодня, ага",
        "Ну конечно, сейчас всё брошу и побегу, держи карман",
        "Сарказм: я в восторге от этой очереди", "Ха-ха, очень смешно, почти",
        "Шутка, не воспринимай всерьёз", "Ага, три раза, жди",
        "Да, сейчас, размечтался", "Ой, ну тебя, шутник",
        "Бля, ну ты выдал", "Пиздец, как смешно", "Сука, какой талант",
        "Нахуй этот дождь, надоел", "Да ладно, серьёзно?", "Ты чего такой хмурый?",
        "Спасибо, что выслушал", "Крепись, всё получится", "Молодчина, так держать",
        "Приятного чаепития", "Хорошей дороги", "Лёгкого рабочего дня",
        "Ну наконец-то, поздравляю", "Красота, что тут скажешь", "Да-да, конечно, рассказывай",
        "Ага, жди, два раза", "Вот это новости, конечно", "Сочувствую, держись",
    ]
    for family in range(5):
        split = split_of(family + 1)
        added = attempts = 0
        while added < 20 and attempts < 12000:
            attempts += 1
            base = rng.choice(social_bases)
            prefix = rng.choice(["", "О, ", "А, ", "Эй, ", "Ну, ", "Ой, "])
            text = fix_prefix(prefix, base) + rng.choice(["", "!", " 🙂", ")", "!!"])
            if rng.random() < 0.2:
                text = typo(text, rng)
            role = "peer" if added % 2 == 0 else "owner"
            if out.add(split, role, text, group=f"final_social:{family}",
                       category="greeting_social_sarcasm", expected_label="ignore", expected_task=False,
                       expected_executor=None, expected_temporal=None):
                added += 1

    # question_info: 4 families × 20 = 80
    question_bases = [
        "Ты уже посмотрел заявку?", "Когда будет готово?", "Где лежат накладные?",
        "Что по бюджету на месяц?", "Кто оплачивал проездной?", "Сколько вышло по счёту?",
        "Ты сейчас где?", "Как долго ждать доставку?", "Почему не отвечаешь?",
        "Что решили по отпуску?", "Какой адрес пункта выдачи?", "Ты уже дома?",
        "Когда освободишься?", "Что с балансом?", "Почему письмо не пришло?",
        "Сколько стоит билет?", "Ты уже поужинал?", "Где ключи от дачи?",
        "Кто заберёт цветы?", "Как лучше поступить?", "Что посоветуешь по отпуску?",
        "Куда поехать в июне?", "Ты читал новости?", "Что думаешь о проекте?",
        "Когда начинается концерт?", "Где встречаемся вечером?", "Ты когда вернёшься?",
        "Как настроение вообще?", "Что интересного?", "Кто это написал?",
        "У тебя всё в порядке?", "Ты уверен в этом?",
    ]
    for family in range(4):
        split = split_of(family + 2)
        added = attempts = 0
        while added < 20 and attempts < 12000:
            attempts += 1
            base = rng.choice(question_bases)
            prefix = rng.choice(["", "Слушай, ", "Кстати, ", "Ну, ", "Скажи, ", "Блин, "])
            text = fix_prefix(prefix, base)
            role = "peer" if (added + family) % 2 else "owner"
            if out.add(split, role, text, group=f"final_question:{family}",
                       category="question_info", expected_label="ignore", expected_task=False,
                       expected_executor=None, expected_temporal=None):
                added += 1

    # immediate_local: 4 families × 20 = 80
    immediate_bases = [
        "Подай полотенце", "Принеси чай", "Закрой кран", "Включи вентилятор",
        "Открой штору", "Подвинь стул", "Убери чашку со стола", "Дай зарядку на минуту",
        "Забери кружку", "Подойди сюда на секунду", "Выключи телевизор", "Принеси ложку",
        "Передай салфетку", "Закрой форточку", "Открой дверь", "Выключи свет",
        "Включи лампу", "Подай тарелку", "Дай сахар", "Подними пульт",
        "Принеси воду", "Принеси стакан", "Дай ручку на секунду", "Закрой дверь",
        "Убери тарелку со стола", "Дай мне телефон", "Передай пульт", "Включи чайник",
    ]
    for family in range(4):
        split = split_of(family)
        added = attempts = 0
        while added < 20 and attempts < 12000:
            attempts += 1
            base = rng.choice(immediate_bases)
            prefix = rng.choice(["", "Слушай, ", "Пожалуйста, ", "Плиз, ", "Эй, "])
            suffix = rng.choice(["", ".", "!", ", пожалуйста"])
            text = fix_prefix(prefix, base) + suffix
            role = "peer" if (added + family) % 4 else "owner"
            if out.add(split, role, text, group=f"final_immediate:{family}",
                       category="immediate_local", expected_label="ignore", expected_task=False,
                       expected_executor=None, expected_temporal=None):
                added += 1

    # past_report: 4 families × 20 = 80
    past_bases = [
        "Вчера отправил накладные, всё готово", "Я уже оплатил проездной",
        "Мы всё согласовали с заказчиком", "Проверил баланс, ошибок нет",
        "Отправил приглашения утром", "Позвонил курьеру, сказали ждать",
        "Купил корм для кота по дороге", "Забрал билеты ещё вчера",
        "Я уже подписал договор подряда", "Она написала, что всё хорошо",
        "Мы вчера созвонились", "Он оплатил счёт за воду",
        "Я сдал отчёт в понедельник", "Смету отправил, уже в почте",
        "Сводку подготовил, лежит в папке", "Визитки заказал, всё отлично",
        "Я уже обсудил всё с руководителем", "Вечером доделал вёрстку",
        "Платежи сверил, расхождений нет", "Договор подписали, можно выдохнуть",
        "Мама звонила, спрашивала про дачу", "Утром встретил коллегу в метро",
        "Проверил доступность сайта, всё работает", "Уже перевёл остаток оплаты",
        "Резервные копии проверил, ошибок нет", "Выгрузку сделал, всё готово",
        "Записался к стоматологу на пятницу", "Цветы купил, спрятал",
        "Созвонились, всё обсудили", "Я всё понял, спасибо",
        "Уже отправил копии документов, поздно", "Вчера весь вечер разбирал входящие",
        "Проверил заявку, там тишина", "Отменил переговорную, не успевал",
        "Форму заказа заполнил, отправил",
    ]
    for family in range(4):
        split = split_of(family + 1)
        added = attempts = 0
        while added < 20 and attempts < 12000:
            attempts += 1
            base = rng.choice(past_bases)
            prefix = rng.choice(["", "Слушай, ", "Кстати, ", "Ну, ", "Честно, "])
            text = fix_prefix(prefix, base) + rng.choice(["", ".", ")", "!"])
            if rng.random() < 0.15:
                text = typo(text, rng)
            role = "peer" if added % 2 else "owner"
            if out.add(split, role, text, group=f"final_past:{family}",
                       category="past_report", expected_label="ignore", expected_task=False,
                       expected_executor=None, expected_temporal=None):
                added += 1

    # wish_hypothetical_quote: 4 families × 20 = 80
    wish_bases = [
        "Вот бы завтра не вставать к будильнику", "Если бы ты отправил вчера, было бы проще",
        "Он сказал: завтра всё согласуем", "В чате написали: не забудь про встречу",
        "Представь, завтра открытие фестиваля!", "Мечтаю выспаться в воскресенье",
        "Хорошо бы нам съездить в Карелию", "Если бы я заказал билеты заранее",
        "Мама просила передать: позвони ей", "В книге написали: отправь письмо",
        "Цитата: завтра всё проверим", "Шутка, купи цветы",
        "Если бы не отчёт, я бы всё успел", "Вот бы кто-нибудь сделал выгрузку за меня",
        "Представь себе, завтра всё закроют", "Если получится, сходим в театр",
        "Было бы здорово отдохнуть в июне", "Сказали, что завтра привезут мебель",
        "В новостях написали: завтра перезапуск", "Коллега сказал: «Завтра пришли накладные»",
        "Он спросил: «Ты завтра отправишь документы?»", "Типа завтра всё сделаем, ага",
        "Вот бы завтра не работать", "Если бы завтра отменили планёрку",
        "Мечтаю наконец закончить ремонт", "Представь, что завтра уже пятница",
        "Если бы ты позвонил раньше", "Я бы завтра всё сдал, если бы не погода",
        "Кто-то сказал: завтра дедлайн", "В инструкции написано: нажми кнопку",
        "Шутка, я уже отправил", "Это сарказм: конечно, завтра всё сделаю",
        "Вот бы завтра отключили интернет", "Если бы мне дали отпуск завтра",
    ]
    for family in range(4):
        split = split_of(family + 2)
        added = attempts = 0
        while added < 20 and attempts < 12000:
            attempts += 1
            base = rng.choice(wish_bases)
            prefix = rng.choice(["", "Слушай, ", "Кстати, ", "Ну, "])
            text = fix_prefix(prefix, base) + rng.choice(["", ".", "!", ")"])
            role = "peer" if (added + family) % 2 else "owner"
            if out.add(split, role, text, group=f"final_wish:{family}",
                       category="wish_hypothetical_quote", expected_label="ignore", expected_task=False,
                       expected_executor=None, expected_temporal=None):
                added += 1

    # uncertain_ambiguous: 4 families × 15 = 60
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
    for family in range(4):
        split = split_of(family)
        added = attempts = 0
        while added < 15 and attempts < 12000:
            attempts += 1
            base = rng.choice(uncertain_bases)
            prefix = rng.choice(["", "Ну, ", "Слушай, ", "Блин, ", "Короче, "])
            text = fix_prefix(prefix, base) + rng.choice(["", ".", "...", ", хз"])
            role = "peer" if added % 3 else "owner"
            if out.add(split, role, text, group=f"final_uncertain:{family}",
                       category="uncertain_ambiguous", expected_label="ignore", expected_task=False,
                       expected_executor=None, expected_temporal=None):
                added += 1
    return out.rows


def build_temporal():
    phrases = list(TIME)
    rows = []
    seen = set()
    contexts = [
        lambda p: p, lambda p: f"слушай, {p}", lambda p: f"кстати, {p}",
        lambda p: f"ну, {p}", lambda p: f"срочно, {p}", lambda p: f"плиз, {p}",
    ]
    idx = 0
    while len(rows) < 100:
        idx += 1
        phrase = phrases[(idx * 11 + idx // len(phrases) * 3) % len(phrases)]
        text = contexts[(idx + len(rows)) % len(contexts)](phrase)
        if text in seen:
            text = f"{rng_prefix(idx)} {phrase} {['', '.', '!'][idx % 3]}"
        if text in seen:
            continue
        seen.add(text)
        spec = TIME[phrase]
        rows.append({
            "id": f"FTMP-{len(rows)+1:04d}",
            "split": split_of(len(rows) // 6),
            "group": f"temporal:{phrases.index(phrase)}",
            "zone": ZONE, "stamp": STAMP, "text": text,
            "expected_precision": spec["precision"],
            "expected_due": spec["due"], "expected_end": spec["end"],
        })
    return rows


def rng_prefix(index):
    return ["Слушай,", "Кстати,", "Плиз,", "Срочно:", "Ну,"][index % 5]


def build_multitask():
    rng = random.Random(256910)
    rows = []
    seen = set()
    for family in range(4):
        split = split_of(family)
        added = attempts = 0
        while added < 20 and attempts < 4000:
            attempts += 1
            chosen = rng.sample(ACTIONS, 2 if family < 3 else 2)
            if family == 0:
                clauses = [f"{a[0]} {a[3]}" for a in chosen]
                text = "; ".join(clauses)
                expected = clauses
                role = "peer"
            elif family == 1:
                clauses = [f"{a[0]} {a[3]}" for a in chosen]
                text = ", потом ".join(clauses)
                expected = clauses
                role = "peer"
            elif family == 2:
                clauses = [f"{a[0]} {a[3]}" for a in chosen]
                text = ". ".join(c[0].upper() + c[1:] for c in clauses)
                expected = clauses
                role = "peer"
            else:
                times = rng.sample([t for t in TIME if t not in ("сегодня в 16:00",)], 2)
                clauses = [f"я {times[i]} {a[2]} {a[3]}" for i, a in enumerate(chosen)]
                text = ", потом ".join(clauses)
                expected = [f"я {a[2]} {a[3]}" for a in chosen]
                role = "owner"
            if text in seen:
                continue
            seen.add(text)
            rows.append({
                "id": f"FMUL-{len(rows)+1:04d}", "split": split,
                "group": f"multitask:{family}", "role": role, "text": text,
                "expected_actions": expected,
            })
            added += 1
    return rows


def build_clarifications():
    rng = random.Random(256911)
    rows = []
    actions = ACTIONS[:30]
    for family in range(6):
        split = split_of(family)
        added = attempts = 0
        while added < 10 and attempts < 1000:
            attempts += 1
            imp, inf, fut, obj = rng.choice(actions)
            task_text = f"{imp} {obj}"
            if family == 0:
                messages = [{"sender": "peer", "text": task_text},
                            {"sender": "peer", "text": rng.choice(["только завтра в 11:30", "давай лучше завтра в 11:30"])}]
                expected = {"count": 1, "status": "SCHEDULED", "due_hm": [11, 30], "day_offset": 1}
            elif family == 1:
                messages = [{"sender": "peer", "text": task_text + " завтра в 10:00"},
                            {"sender": "peer", "text": rng.choice(["лучше в пятницу в 11:00", "давай в пятницу в 11:00"])}]
                expected = {"count": 1, "status": "SCHEDULED", "due_hm": [11, 0], "weekday": 4}
            elif family == 2:
                messages = [{"sender": "peer", "text": task_text + " завтра в 12:00"},
                            {"sender": "peer", "text": rng.choice(["без срока", "убери срок"])}]
                expected = {"count": 1, "status": "PENDING", "due": None}
            elif family == 3:
                messages = [{"sender": "peer", "text": task_text},
                            {"sender": "peer", "text": rng.choice(["отбой", "отмени задачу"])}]
                expected = {"count": 1, "status": "CANCELLED"}
            elif family == 4:
                messages = [{"sender": "peer", "text": task_text},
                            {"sender": "voice", "text": rng.choice(["только в DOCX", "лучше в DOCX"])}]
                expected = {"count": 1, "body_contains": "DOCX"}
            else:
                messages = [{"sender": "peer", "text": task_text + " завтра в 15:00"},
                            {"sender": "voice", "text": rng.choice(["давай в 18:00", "лучше в 18:00"])}]
                expected = {"count": 1, "status": "SCHEDULED", "due_hm": [18, 0], "day_offset": 1}
            rows.append({
                "id": f"FCLR-{len(rows)+1:04d}", "split": split,
                "group": f"clarification:{family}", "messages": messages, "expected": expected,
            })
            added += 1
    return rows


def build_scenarios():
    rng = random.Random(256912)
    rows = []
    actions = ACTIONS[:30]
    for family in range(4):
        split = split_of(family)
        added = attempts = 0
        while added < 10 and attempts < 1000:
            attempts += 1
            imp, inf, fut, obj = rng.choice(actions)
            other_imp, other_inf, other_fut, other_obj = rng.choice([a for a in actions if a[3] != obj])
            if family == 0:
                messages = [
                    {"sender": "peer", "text": rng.choice(["Привет, как настроение?", "Слушай, что нового?", "Ну как ты?"])},
                    {"sender": "owner", "text": rng.choice(["Да нормально, работаю", "Всё хорошо, спасибо", "Потихоньку, устал"])},
                    {"sender": "peer", "text": f"{imp} {obj} {rng.choice(['завтра', 'до вечера', 'через час'])}"},
                ]
                expected = {"count": 1, "status": "SCHEDULED"}
            elif family == 1:
                messages = [
                    {"sender": "peer", "text": f"{imp} {obj}"},
                    {"sender": "peer", "text": "кстати, как там погода?"},
                    {"sender": "owner", "text": "Солнечно"},
                    {"sender": "peer", "text": "давай лучше в пятницу в 11:00"},
                ]
                expected = {"count": 1, "status": "PENDING", "due": None}
            elif family == 2:
                messages = [
                    {"sender": "voice", "text": f"{imp} {obj}"},
                    {"sender": "voice", "text": "давай в 18:00"},
                ]
                expected = {"count": 1, "status": "SCHEDULED", "due_hm": [18, 0]}
            else:
                messages = [
                    {"sender": "peer", "text": "Он сказал, что завтра всё отправит"},
                    {"sender": "owner", "text": "Ну пусть отправляет"},
                    {"sender": "peer", "text": rng.choice(["Ага, сейчас, размечтался", "Шутка, надеюсь", "Ну посмотрим"])},
                    {"sender": "peer", "text": f"напомни мне завтра {inf} {obj}"},
                ]
                expected = {"count": 1, "status": "SCHEDULED"}
            rows.append({
                "id": f"FSCN-{len(rows)+1:04d}", "split": split,
                "group": f"scenario:{family}", "messages": messages, "expected": expected,
            })
            added += 1
    return rows


def build_voice():
    rng = random.Random(256913)
    rows = []
    actions = ACTIONS[:30]
    times = ["завтра", "через час", "завтра в 11:30", "к пятнице", "после обеда" if False else "до вечера", "сегодня вечером", "через три часа", "в понедельник", "завтра утром", "до пятницы"]
    seen = set()
    for family in range(6):
        split = split_of(family)
        added = attempts = 0
        while added < 10 and attempts < 2000:
            attempts += 1
            imp, inf, fut, obj = rng.choice(actions)
            time_phrase = rng.choice(times)
            if family == 0:
                text = f"{imp} {obj} {time_phrase}"
                role, expected_task, expected_executor = "peer", True, "OWNER"
            elif family == 1:
                text = f"{time_phrase} {imp} {obj}"
                role, expected_task, expected_executor = "peer", True, "OWNER"
            elif family == 2:
                text = f"напомни мне {time_phrase} {inf} {obj}"
                role, expected_task, expected_executor = "peer", True, "OWNER"
            elif family == 3:
                text = f"можешь {time_phrase} {inf} {obj}?"
                role, expected_task, expected_executor = "peer", True, "OWNER"
            elif family == 4:
                text = f"я {time_phrase} {fut} {obj}"
                role, expected_task, expected_executor = "owner", True, "OWNER"
            else:
                text = rng.choice([
                    "привет, как настроение, что нового", "да нормально всё, спасибо",
                    "вчера отправил накладные, всё готово", "он сказал, что завтра всё отправит",
                    "может быть завтра получится", "давай потом как-нибудь",
                    "ничего не надо делать, я сам", "ты уже посмотрел заявку",
                    "да конечно сейчас всё брошу и побегу", "кот опять уснул на клавиатуре",
                ])
                role = "peer" if family == 5 and added % 2 else "owner"
                expected_task, expected_executor = False, None
            if (text, role) in seen:
                continue
            seen.add((text, role))
            rows.append({
                "id": f"FVOI-{len(rows)+1:04d}", "split": split,
                "group": f"voice:{family}", "role": role, "text": text,
                "expected_task": expected_task, "expected_executor": expected_executor,
            })
            added += 1
    return rows


def build_antispam():
    rng = random.Random(256914)
    kinds = [
        "replay_same_mid", "restart_replay", "multi_action_replay", "silent_candidate",
        "overdue_once", "protected_ignored", "uncertain_ignored", "group_key",
        "duplicate_text_different_mid", "voice_replay",
    ]
    rows = []
    for idx in range(40):
        kind = kinds[idx % len(kinds)]
        imp, inf, fut, obj = ACTIONS[idx % len(ACTIONS)]
        if kind == "replay_same_mid":
            spec = {"kind": kind, "text": f"{imp} {obj} завтра", "replays": 2 + idx % 3}
        elif kind == "restart_replay":
            spec = {"kind": kind, "text": f"{imp} {obj} через час"}
        elif kind == "multi_action_replay":
            chosen = [ACTIONS[idx % len(ACTIONS)]]
            step = 9
            while len(chosen) < 3:
                cand = ACTIONS[(idx + step * len(chosen)) % len(ACTIONS)]
                if all((cand[0], cand[3]) != (c[0], c[3]) for c in chosen):
                    chosen.append(cand)
                step += 7
            spec = {"kind": kind, "text": "; ".join(f"{c[0]} {c[3]}" for c in chosen)}
        elif kind == "silent_candidate":
            spec = {"kind": kind, "text": rng.choice(["давай завтра созвонимся", "го в пятницу встретимся", "давай через час обсудим отпуск"])}
        elif kind == "overdue_once":
            spec = {"kind": kind, "text": f"{imp} {obj} через минуту"}
        elif kind == "protected_ignored":
            spec = {"kind": kind, "text": f"{imp} {obj} завтра"}
        elif kind == "uncertain_ignored":
            spec = {"kind": kind, "text": rng.choice(["может, завтра сделаю", "наверное, отправлю", "хз, подумаю потом"])}
        elif kind == "group_key":
            second = ACTIONS[(idx + 13) % len(ACTIONS)]
            if (second[0], second[3]) == (imp, obj):
                second = ACTIONS[(idx + 14) % len(ACTIONS)]
            spec = {"kind": kind, "text": f"{imp} {obj}; {second[0]} {second[3]}"}
        else:
            spec = {"kind": kind, "text": f"{imp} {obj} завтра"}
        rows.append({"id": f"FASP-{idx+1:04d}", "split": split_of(idx // 5),
                     "group": f"antispam:{kind}", **spec})
    return rows


def build_cleanup():
    faulty = [
        "Слышь, подай салфетку", "Ну ты даёшь, серьёзно", "Кот опять уснул на клавиатуре",
        "Петя завтра сам всё отправит", "Типа завтра всё сделаем", "Дай зарядку на минуту",
        "Отметь на истории", "Ты уже посмотрел заявку", "Вчера отправил накладные, всё готово",
        "Да конечно, сейчас всё брошу", "Он сказал, что завтра всё отправит", "Может, завтра получится",
        "Убери чашку со стола", "Подойди сюда на секунду", "Давай потом",
    ]
    valid = [
        "Проверь резервные копии завтра", "Отправь коммерческое предложение через час",
        "Оплати счёт за воду до вечера", "Напомни мне завтра позвонить в страховую",
        "Я завтра подготовлю сводку за квартал", "Подпиши договор подряда к пятнице",
    ]
    rows = []
    for idx in range(30):
        rows.append({
            "id": f"FCLN-{idx+1:04d}", "split": split_of(idx // 4),
            "group": f"cleanup:{idx % 10}",
            "faulty_text": faulty[idx % len(faulty)],
            "valid_text": valid[(idx * 3) % len(valid)],
            "faulty_role": "peer",
        })
    return rows


def write_jsonl(path, rows):
    path.write_text("".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows),
                    encoding="utf-8", newline="\n")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=OUT)
    args = parser.parse_args()
    out = args.output
    out.mkdir(parents=True, exist_ok=True)
    builders = {
        "labeled.jsonl": build_labeled,
        "temporal.jsonl": build_temporal,
        "multitask.jsonl": build_multitask,
        "clarifications.jsonl": build_clarifications,
        "scenarios.jsonl": build_scenarios,
        "voice.jsonl": build_voice,
        "antispam.jsonl": build_antispam,
        "cleanup.jsonl": build_cleanup,
    }
    manifest = {
        "format": 1, "version": "2.5.6", "name": "final-natural-russian-256",
        "synthetic_only": True,
        "description": "Fresh post-fix natural Russian holdout: slang, profanity, typos, incomplete phrases, sarcasm, ambiguity, topic switches and long dialogues; no text overlap with earlier corpora.",
        "timezone": ZONE, "base_datetime": BASE.isoformat(), "base_stamp": STAMP,
        "splits": list(SPLITS), "files": {},
    }
    for name, builder in builders.items():
        rows = builder()
        write_jsonl(out / name, rows)
        data = (out / name).read_bytes()
        manifest["files"][name] = {"rows": len(rows), "sha256": hashlib.sha256(data).hexdigest()}
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
