"""Independent frozen holdout builder for Memory 2.0 (2.5.7 RC).

Generates authored synthetic Russian conversational examples with a different
seed and sentence frames from the train/dev pool.  The holdout is frozen
before the final evaluation: it is never used to author rules or thresholds.
The builder enforces exact-normalised uniqueness across train/dev/holdout and
reports character 5-gram near-duplicate audit results.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import random
import re

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "qa" / "memory_257"

ACTIONS = [
    ("принеси", "принести", "принесу", "документы"),
    ("передай", "передать", "передам", "договор"),
    ("запиши", "записать", "запишу", "клиента"),
    ("распечатай", "распечатать", "распечатаю", "договор"),
    ("сверь", "сверить", "сверю", "остатки"),
    ("почини", "починить", "починю", "принтер"),
    ("вынеси", "вынести", "вынесу", "мусор"),
    ("убери", "убрать", "уберу", "квартиру"),
    ("приготовь", "приготовить", "приготовлю", "ужин"),
    ("загрузи", "загрузить", "загружу", "таблицу"),
    ("отвези", "отвезти", "отвезу", "посылку"),
    ("переведи", "перевести", "переведу", "деньги"),
    ("свари", "сварить", "сварю", "суп"),
    ("покорми", "покормить", "покормлю", "кота"),
    ("вызови", "вызвать", "вызову", "мастера"),
    ("закажи", "заказать", "закажу", "такси"),
    ("забронируй", "забронировать", "забронирую", "столик"),
    ("подпиши", "подписать", "подпишу", "договор"),
    ("отправь", "отправить", "отправлю", "письмо"),
    ("позвони", "позвонить", "позвоню", "брату"),
    ("купи", "купить", "куплю", "продукты"),
    ("оплати", "оплатить", "оплачу", "счёт"),
    ("проверь", "проверить", "проверю", "почту"),
    ("найди", "найти", "найду", "ключи"),
    ("сдай", "сдать", "сдам", "книгу"),
    ("забери", "забрать", "заберу", "заказ"),
    ("пришли", "прислать", "пришлю", "фото"),
    ("скинь", "скинуть", "скину", "ссылку"),
    ("оформи", "оформить", "оформлю", "визу"),
]
TIMES = [
    "", "сегодня", "завтра", "послезавтра", "через час", "через полчаса",
    "через два дня", "вечером", "утром", "после обеда", "к пяти", "до шести",
    "в полвторого", "полтретьего", "без пятнадцати восемь",
    "в следующую пятницу", "на выходных", "через неделю", "20 июня",
    "в пятницу", "в понедельник", "в 15:00",
]
NAMES = ["Аня", "Олег", "Костя", "Юля", "Миша", "Света", "Артём", "Вика",
         "Гриша", "Ксюша", "Рома", "Ника"]


def norm(text):
    return " ".join(re.findall(r"[а-яёa-z0-9]+", text.casefold().replace("ё", "е")))


def row(category, text, role, task, hard=""):
    return {
        "id": None, "category": category, "role": role, "text": text.strip(),
        "expected_task": bool(task), "expected_label": "task" if task else "ignore",
        "hard": hard,
    }


def _pick(rng, seq):
    return seq[rng.randrange(len(seq))]


def build_pools(rng):
    cats = {}

    def add(name, items):
        seen = set()
        out = []
        for item in items:
            key = norm(item["text"])
            if key and key not in seen:
                seen.add(key)
                out.append(item)
        cats[name] = out

    # --- positives -------------------------------------------------------
    items = []
    prefixes = ["", "Слушай, ", "Пожалуйста, ", "Так, ", "Короче, ", "Ладно, ",
                "Срочно: ", "Будь добр, ", "Смотри, "]
    for i in range(150):
        imp, inf, fut, obj = _pick(rng, ACTIONS)
        time = _pick(rng, TIMES)
        suffix = _pick(rng, ["", ", пожалуйста", ", срочно", ", плиз", "!"])
        text = f"{_pick(rng, prefixes)}{imp} {obj} {time}{suffix}".replace("  ", " ").strip()
        items.append(row("task_direct_request", text, "peer", True))
    add("task_direct_request", items)

    items = []
    polite_frames = [
        "Если не сложно, {imp} {obj} {time}",
        "Будь любезен, {imp} {obj} {time}",
        "Будь добра, {imp} {obj} {time}",
        "Не мог бы ты {time} {inf} {obj}?",
        "Сможешь {time} {inf} {obj}?",
        "Можешь {time} {inf} {obj}?",
        "Прошу тебя, {imp} {obj} {time}",
        "Сделай одолжение, {imp} {obj} {time}",
        "{imp} {obj} {time}, пожалуйста",
        "Не могла бы ты {time} {inf} {obj}?",
    ]
    for i in range(95):
        imp, inf, fut, obj = _pick(rng, ACTIONS)
        time = _pick(rng, TIMES)
        frame = _pick(rng, polite_frames)
        text = frame.format(imp=imp, inf=inf, obj=obj, time=time).replace("  ", " ").strip()
        items.append(row("task_polite_request", text, "peer", True))
    add("task_polite_request", items)

    items = []
    reminder_frames = [
        "Напомни мне {time} {inf} {obj}",
        "Напомни, пожалуйста, {time} {inf} {obj}",
        "Не забудь {time} {imp} {obj}",
        "Не забудь, пожалуйста, {time} {imp} {obj}",
        "Смотри не забудь {time} {imp} {obj}",
        "Напомни мне про {obj} {time}",
        "Напомни мне, пожалуйста, про {obj} {time}",
    ]
    for i in range(80):
        imp, inf, fut, obj = _pick(rng, ACTIONS)
        time = _pick(rng, TIMES)
        text = _pick(rng, reminder_frames).format(
            imp=imp, inf=inf, obj=obj, time=time
        ).replace("  ", " ").strip()
        items.append(row("task_reminder", text, "peer", True))
    add("task_reminder", items)

    items = []
    obligation_frames = [
        "Мне нужно {time} {inf} {obj}",
        "Мне надо {time} {inf} {obj}",
        "Надо {time} {inf} {obj}",
        "Я должен {time} {inf} {obj}",
        "Мне необходимо {time} {inf} {obj}",
        "Я обязан {time} {inf} {obj}",
        "Я {time} обещаю {inf} {obj}",
        "Обещаю {time} {inf} {obj}",
    ]
    for i in range(85):
        imp, inf, fut, obj = _pick(rng, ACTIONS)
        time = _pick(rng, TIMES)
        text = _pick(rng, obligation_frames).format(
            imp=imp, inf=inf, obj=obj, time=time
        ).replace("  ", " ").strip()
        items.append(row("task_owner_obligation", text, "owner", True))
    add("task_owner_obligation", items)

    items = []
    for i in range(60):
        imp, inf, fut, obj = _pick(rng, ACTIONS)
        time = _pick(rng, TIMES)
        form = i % 5
        if form == 0:
            text = f"Я {time} {fut} {obj}"
        elif form == 1:
            text = f"{time} я {fut} {obj}"
        elif form == 2:
            text = f"Я {time} точно {fut} {obj}"
        elif form == 3:
            text = f"Я {time} обязательно {fut} {obj}"
        else:
            text = f"Обещаю {time} {fut} {obj}"
        text = text.replace("  ", " ").strip()
        items.append(row("task_owner_commitment", text, "owner", True))
    add("task_owner_commitment", items)

    items = []
    joint_frames = [
        "Давай {time} встретимся", "Давай {time} созвонимся",
        "Мы договорились {time} встретиться", "Мы договорились {time} созвониться",
        "Предлагаю {time} встретиться", "Предлагаю {time} обсудить {obj}",
        "Давай {time} обсудим {obj}",
    ]
    for i in range(45):
        imp, inf, fut, obj = _pick(rng, ACTIONS)
        time = _pick(rng, TIMES)
        text = _pick(rng, joint_frames).format(time=time, obj=obj).replace("  ", " ").strip()
        items.append(row("task_joint_agreement", text, "peer", True))
    add("task_joint_agreement", items)

    items = []
    for i in range(60):
        a = _pick(rng, ACTIONS)
        b = _pick(rng, ACTIONS)
        t1 = _pick(rng, TIMES)
        t2 = _pick(rng, TIMES)
        sep = _pick(rng, [", ", "; ", " и ", ", потом "])
        piece1 = f"{a[0]} {a[3]} {t1}".strip()
        piece2 = f"{b[0]} {b[3]} {t2}".strip()
        items.append(row("task_multitask", f"{piece1}{sep}{piece2}", "peer", True))
    add("task_multitask", items)

    items = []
    typo_frames = [
        "{imp} {obj} {time}", "{imp} {obj} {time}", "{imp} {obj} {time}",
    ]
    for i in range(55):
        imp, inf, fut, obj = _pick(rng, ACTIONS)
        time = _pick(rng, TIMES)
        mode = i % 4
        if mode == 0:
            # one-letter deletion in a longer imperative verb
            position = 1 + (i % max(1, len(imp) - 2))
            typo_imp = (imp[:position] + imp[position + 1:]) if len(imp) >= 6 else imp
            text = f"{typo_imp} {obj} {time}" if typo_imp != imp else f"{imp} {obj[:-1]}{obj[-1]} {time}"
        elif mode == 1:
            # typo in the object, the imperative verb remains intact
            position = 1 + (i % max(1, len(obj) - 2))
            obj_typo = obj[:position] + obj[position]  # duplicated letter
            text = f"{imp} {obj_typo} {time}"
        elif mode == 2:
            # common vowel confusion typo in a longer imperative verb
            swaps = {"о": "а", "а": "о", "е": "и", "и": "е", "я": "и"}
            changed = None
            for idx in range(1, len(imp)):
                if imp[idx] in swaps:
                    changed = imp[:idx] + swaps[imp[idx]] + imp[idx + 1:]
                    break
            typo_imp = changed if changed and len(imp) >= 6 else imp
            text = (f"{typo_imp} {obj} {time}" if typo_imp != imp
                    else f"{imp} {obj[:-1]}ь {time}")
        else:
            position = 1 + (i % max(1, len(obj) - 2))
            obj_typo = obj[:position] + obj[position:]
            text = f"Слушай, {imp} {obj_typo} {time}".replace("  ", " ").strip()
        items.append(row("task_typo", text.strip(), "peer", True, hard="hard_positive"))
    add("task_typo", items)

    items = []
    prof_frames = [
        "Отправь, {prof}, {obj} {time}", "Купи, {prof}, {obj} {time}",
        "Сделай, {prof}, уже {obj} {time}", "Забери, {prof}, {obj} {time}",
        "{imp}, {prof}, {obj} {time}", "Да {imp} же, {prof}, {obj} {time}",
    ]
    profs = ["блять", "блин", "нахуй", "сука", "хуй знает"]
    for i in range(35):
        imp, inf, fut, obj = _pick(rng, ACTIONS)
        time = _pick(rng, TIMES)
        # keep explicit action verbs with profanity; "хуй знает" only in tails
        prof = _pick(rng, profs[:4])
        frame = _pick(rng, prof_frames)
        text = frame.format(prof=prof, obj=obj, time=time, imp=imp).replace("  ", " ").strip()
        # This generator line may create odd sentences for non-matching frames.
        if frame.startswith("Сделай"):
            text = f"Сделай, {prof}, уже {imp} {obj} {time}".replace("  ", " ").strip()
        items.append(row("task_with_profanity", text, "peer", True))
    items = items + [
        row("task_with_profanity", t, "peer", True)
        for t in [
            "Отправь, блять, отчёт завтра", "Купи, нахуй, хлеб вечером",
            "Позвони, сука, врачу до шести", "Забери, нахуй, документы после обеда",
            "Сделай, блять, уже эту задачу", "Оплати, блин, интернет сегодня",
        ]
    ]
    add("task_with_profanity", items)

    items = []
    hard_pos = [
        "Дай мне завтра книгу", "Дай мне сегодня ключи от машины",
        "Сделай милость, купи молоко вечером", "Сделай одолжение, позвони маме завтра",
        "Забери посылку, дай бог успеешь до закрытия",
        "Отправь отчёт, дай бог успеешь до шести",
        "Не забудь, пожалуйста, оплатить интернет до вечера",
        "Напомни мне завтра про экзамен", "Я завтра обязательно отправлю отчёт",
        "Можешь завтра скинуть отчёт?", "Сможешь к пятнице оформить страховку?",
        "Мне нужно завтра забрать посылку", "Купи, блять, уже этот хлеб",
        "Сделай одолжение, отправь документы завтра", "Будь добр, позвони маме вечером",
        "Не мог бы ты завтра проверить сервер?", "Надо бы оплатить интернет до пятницы",
        "Я не забуду до вечера сверить смету", "Сходи за хлебом и забери заказ",
        "Напомни, пожалуйста, завтра про экзамен", "Если не сложно, проверь сервер сегодня",
        "Будь любезен, отправь письмо до обеда", "Прошу тебя, забери документы после работы",
        "Смотри не забудь позвонить брату завтра",
    ]
    for text in hard_pos:
        items.append(row("hard_positive", text, "peer", True, hard="hard_positive"))
    add("hard_positive", items)

    # --- negatives -------------------------------------------------------
    items = []
    opt_markers = [
        "Дай бог", "Не дай бог", "Бог даст", "Боже упаси", "Не приведи господь",
        "Слава богу", "Вот бы", "Хорошо бы", "Скорее бы", "Хоть бы",
        "Мечтаю", "Хочется", "Если бы", "Так бы и", "Господи, помоги",
        "Господи, благослови", "Дай господи",
    ]
    opt_tails = [
        "всё получилось", "успеть на электричку", "сдать сессию", "найти работу",
        "добраться без пробок", "выспаться", "отдохнуть на море", "всё наладилось",
        "завтра повезёт", "купить билеты", "закончить ремонт", "дожить до пятницы",
        "сдать проект", "найти время", "всё успеется", "не опоздать",
        "поехать в отпуск", "найти лекарства", "выздороветь", "всё решилось",
        "получилось отдохнуть", "увидеться с друзьями", "закрыть долги", "сдать экзамен",
    ]
    for m in opt_markers:
        for t in rng.sample(opt_tails, 5):
            sep = " " if not m.endswith(",") else " "
            items.append(row("optative_wish", f"{m} {t}".strip(), "peer", False,
                             hard="hard_negative"))
    add("optative_wish", items)

    items = []
    greetings = [
        "Доброго утра", "Доброе утро, {n}", "Добрый день, {n}", "Добрый вечер",
        "Хорошего дня", "Хорошего вечера", "Отличного настроения", "Удачного дня",
        "Успешной недели", "Спокойной ночи", "Доброй ночи", "Приятного аппетита",
        "Приятного отдыха", "Счастливого пути", "Счастливых выходных",
        "С днём рождения, {n}", "С новым годом", "Ни пуха ни пера", "Удачи",
        "Успехов", "Будь здоров", "Будьте здоровы", "Молодец", "Умница",
        "Всего доброго", "До свидания", "До завтра", "До вечера", "Привет, {n}",
        "Здравствуй, {n}", "Крепкого здоровья", "Хороших выходных",
        "Отличного отдыха", "Счастливого дня", "Доброго пути", "С праздником",
    ]
    for g in greetings:
        if "{n}" in g:
            for n in rng.sample(NAMES, 3):
                items.append(row("greeting_wish", g.format(n=n), "peer", False))
        else:
            items.append(row("greeting_wish", g, "peer", False))
    add("greeting_wish", items)

    items = []
    cores = [
        "Иди нахуй", "Да пошло оно нахуй", "Пошло оно всё", "Нахуй",
        "Блядь", "Какой ужас", "Пиздец", "Какой кошмар", "Охуеть", "Сука",
        "Да ну нафиг", "Да ну нахрен", "Охренеть", "Капец", "Жесть",
        "Убей меня, какой ужас", "Убей меня", "Ты чего творишь", "Отстань",
        "Отвяжись", "Да хоть завтра", "Мне всё равно", "Плевать",
        "Да ладно тебе", "Ты серьёзно?", "Ну нет", "Да ну", "Ага, конечно",
        "Ну давай, конечно", "Ага, сейчас", "Разбежался", "Да ладно",
        "Какой позор", "Что за дичь", "Это бред", "Полный кошмар",
        "Какой стыд", "Вот это ужас", "Просто жуть", "Ничего себе",
        "Вот это да", "Ого", "Вау", "Не может быть", "Караул",
        "Только этого не хватало", "Ну и дела", "Да что ты",
    ]
    pref = ["", "Ну, ", "Ой, ", "Эх, ", "Да, ", "Блять, ", "Слушай, ", "Короче, ", "Просто, "]
    for core in cores:
        items.append(row("emotional_reaction", core, "peer", False,
                         hard="hard_negative" if any(w in core for w in ("нахуй", "ужас", "конечно", "пиздец")) else ""))
        for p in rng.sample(pref[1:], 2):
            items.append(row("emotional_reaction", (p + core).strip(), "peer", False))
    add("emotional_reaction", items)

    items = []
    insult_words = ["дурак", "идиот", "мудак", "тварь", "сука", "дура", "козёл",
                    "придурок", "болван", "кретин", "тупица", "дебил", "нахал", "хам"]
    addr = ["Ты", "Ты вообще", "Ты что,", "Ну ты и", "Эй,", "Слушай, ты", "Да ты", "Вот ты"]
    for a in addr:
        for ins in rng.sample(insult_words, 5):
            text = f"{a} {ins}".strip()
            if a in ("Ты вообще", "Ты что,", "Ну ты и", "Да ты", "Вот ты", "Ты"):
                text += "!"
            items.append(row("insult", text, "peer", False,
                             hard="hard_negative" if ins in ("идиот", "дурак", "тварь") else ""))
    add("insult", items)

    items = []
    idioms = [
        "Держи меня семеро", "Держи карман шире", "Когда рак на горе свистнет",
        "После дождичка в четверг", "Не робкого десятка", "Семь пятниц на неделе",
        "Как снег на голову", "Как вода с гуся", "Лёгок на помине",
        "Как две капли воды", "Ни слуху ни духу", "Как рукой сняло",
        "Не в своей тарелке", "Душа в пятки ушла", "Витать в облаках",
        "Бить баклуши", "Точить лясы", "Лить воду", "Ждать у моря погоды",
        "Делать из мухи слона", "Тянуть кота за хвост", "Прикусить язык",
        "Держать ухо востро", "Зарубить на носу", "Смотреть сквозь пальцы",
        "Ни дать ни взять", "Как по маслу", "От корки до корки",
        "Только этого не хватало", "Охота была", "Подумать только",
        "Мама дорогая", "Господи боже", "Ни в зуб ногой", "В двух словах",
        "Как рыба об лёд", "Вот так номер", "Ну и ну",
    ]
    for t in idioms:
        items.append(row("idiom", t, "peer", False, hard="hard_negative"))
        items.append(row("idiom", f"Ну, {t}".strip(), "peer", False))
    add("idiom", items)

    items = []
    q_frames = [
        "Ты уже {v} {o}?", "Где {p}?", "Куда {p} {v}?", "Когда {e}?",
        "Почему {p} не {v}?", "Как {e}?", "Ты видел {o}?", "Ты слышал про {o}?",
        "Что с {o}?", "Как дела с {o}?", "Где сейчас {p}?", "Ты где?",
        "Как настроение?", "Что нового?", "Как погода?", "Как день прошёл?",
        "Ты спишь?", "Ты уверен?", "Правда, что {e}?", "А ты {v} {o}?",
        "Кто {v}?", "Что ты думаешь про {o}?", "Как тебе {o}?", "Ты помнишь {o}?",
        "Сколько стоит {o}?", "Во сколько {e}?", "Ты собираешься {v}?",
        "Можно узнать про {o}?", "Что посоветуешь насчёт {o}?", "Как лучше {v}?",
        "Зачем {p} {v}?", "Ты знаешь, где {p}?", "Куда делся {o}?",
        "Когда ты вернёшься?", "Ты дома?", "Что будешь на ужин?",
        "Кто звонил?", "Где ключи?", "Что там с работой?", "Как выходные?",
    ]
    q_vs = ["сделал", "написал", "купил", "оплатил", "позвонил", "проверил",
            "видел", "получил", "прочитал", "обсудил", "слышал", "забрал"]
    q_os = ["письмо", "счёт", "билеты", "посылку", "договор", "отчёт", "заказ",
            "файл", "ключи", "книгу", "продукты", "лекарства", "такси", "билет"]
    q_ps = ["он", "она", "мама", "папа", "Петя", "Маша", "брат", "сестра",
            "начальник", "клиент", "курьер", "коллега"]
    q_es = ["встреча", "созвон", "отпуск", "поездка", "дедлайн", "праздник",
            "ремонт", "обед", "экзамен", "переезд", "концерт", "выставка"]
    for i in range(110):
        f = _pick(rng, q_frames)
        text = f.format(v=_pick(rng, q_vs), o=_pick(rng, q_os),
                        p=_pick(rng, q_ps), e=_pick(rng, q_es))
        items.append(row("question_ordinary", text, "peer", False))
    add("question_ordinary", items)

    items = []
    rhet = [
        "Кто так делает?", "Тебе заняться нечем?", "Почему бы и нет?",
        "Что за глупости?", "Как можно так {v}?", "Ты вообще нормальный?",
        "Я похож на волшебника?", "Думаешь, мне легко?", "Кому это нужно?",
        "Зачем мне это?", "Что ты мне мозги делаешь?", "Кто тебе разрешил?",
        "Сколько можно ждать?", "Когда это закончится?", "Куда катится мир?",
        "Серьёзно, это твоё лучшее решение?", "Что за бред?", "Какой смысл?",
        "Ты что, шутишь?", "Это что, шутка?", "Кто вообще так {v}?",
        "Почему всё время я?", "Тебе не стыдно?", "Как тебе не лень?",
        "Ты себя слышишь?", "Разве так {v}?", "Ты серьёзно так думаешь?",
        "Что за ерунда?", "Ты чего творишь?", "Кому ты это говоришь?",
        "Разве это нормально?", "Почему ты так решил?",
    ]
    rhet_v = ["делать", "говорить", "отвечать", "поступать", "решать", "работать", "молчать"]
    for i in range(60):
        text = _pick(rng, rhet).format(v=_pick(rng, rhet_v))
        items.append(row("rhetorical_question", text, "peer", False, hard="hard_negative"))
    add("rhetorical_question", items)

    items = []
    quote_frames = [
        "Он сказал: {a}", "Она сказала: {a}", "Мама сказала: «{a}»",
        "Коллега написал: «{a}»", "Цитирую: {a}", "Он написал: \"{a}\"",
        "Вот сообщение: «{a}»", "Цитата: «{a}»", "Она попросила: «{a}»",
        "Сказали: {a}", "В письме: «{a}»", "Текст был: «{a}»",
        "Мне написали: «{a}»", "В чате: \"{a}\"", "Кто-то сказал: {a}",
        "На доске написано: «{a}»", "Босс передал: «{a}»",
        "В задаче написано: {a}", "В комментарии: «{a}»", "Он говорит: «{a}»",
    ]
    quoted_actions = [
        "купи хлеб", "отправь документы", "оплати интернет", "позвони маме",
        "забери посылку", "подготовь отчёт", "отправь файл до вечера",
        "купи билеты", "позвони врачу", "оплати счёт", "сдай отчёт",
        "забронируй переговорную", "проверь сервер", "подпиши акт",
        "заполни анкету", "скинь фото чека", "закажи канцтовары", "уточни сроки",
        "принеси документы", "покорми кота",
    ]
    for f in quote_frames:
        for a in rng.sample(quoted_actions, 3):
            items.append(row("quote_direct", f.format(a=a), "peer", False, hard="hard_negative"))
    add("quote_direct", items)

    items = []
    rep_subj = [("Он", "m"), ("Она", "f"), ("Петя", "m"), ("Мама", "f"),
                ("Они", "p"), ("Начальник", "m"), ("Клиент", "m"), ("Брат", "m"),
                ("Сестра", "f"), ("Коллега", "m"), ("Друг", "m"), ("Курьер", "m")]
    rep_verbs = [
        ("сказать", ("сказал", "сказала", "сказали")),
        ("говорить", ("говорит", "говорит", "говорят")),
        ("написать", ("написал", "написала", "написали")),
        ("сообщить", ("сообщил", "сообщила", "сообщили")),
        ("ответить", ("ответил", "ответила", "ответили")),
        ("пообещать", ("пообещал", "пообещала", "пообещали")),
        ("передать", ("передал", "передала", "передали")),
    ]
    rep_tails = [
        "что завтра всё отправит", "что уже оплатила", "что купит хлеб",
        "что позвонит вечером", "что приедут завтра", "что подпишет акт",
        "что заберёт посылку", "что отправил отчёт", "что заказала канцтовары",
        "что оплатит завтра", "что встреча отменилась", "что всё готово",
        "что отчёт подписан", "что уже позвонил", "что не сможет прийти",
        "что купил билеты", "что всё сделала", "что завтра выходной",
        "что нужно подождать", "что всё изменилось",
    ]
    for s, gender in rep_subj:
        for _, forms in rng.sample(rep_verbs, 3):
            verb = forms[0] if gender == "m" else forms[1] if gender == "f" else forms[2]
            for tail in rng.sample(rep_tails, 5):
                items.append(row("reported_speech", f"{s} {verb}, {tail}", "peer", False,
                                 hard="hard_negative"))
    add("reported_speech", items)

    items = []
    hyp_markers = ["Допустим,", "Предположим, что", "Если бы", "Представь, что",
                   "Представь себе, что", "Вообрази, будто", "Чисто гипотетически:",
                   "В теории", "Если представить, что", "Как будто", "Словно",
                   "Можно представить, что", "Давай представим, что", "Если вдруг",
                   "Вдруг", "Представим себе, что"]
    hyp_tails = [
        "купи он машину", "завтра пойдёт дождь", "завтра придётся заплатить",
        "я был в городе и позвонил", "надо было отправить отчёт", "встречаешься с клиентом",
        "всё получилось", "завтра нужно оплатить интернет", "отправить документы завтра",
        "можно завтра позвонить", "всё отправить сегодня", "завтра выходной",
        "он завтра позвонит", "мне предложили работу", "мы уже всё сделали",
        "завтра пойдёт снег", "я завтра не успею", "нужно сдать отчёт",
        "всё должно решиться", "он всё оплатил", "завтра всё изменится",
        "мы поедем на море", "я стану директором", "получится сдать экзамен",
        "мы переедем в другой город", "встреча отменится", "он всё узнает",
    ]
    for m in hyp_markers:
        for t in rng.sample(hyp_tails, 4):
            items.append(row("hypothetical", f"{m} {t}", "peer", False, hard="hard_negative"))
    add("hypothetical", items)

    items = []
    third_subj = [("Он", "m"), ("Она", "f"), ("Они", "p"), ("Петя", "m"),
                  ("Маша", "f"), ("Начальник", "m"), ("Клиент", "m"), ("Брат", "m"),
                  ("Сестра", "f"), ("Курьер", "m"), ("Друг", "m"), ("Коллега", "m")]
    third_modal = {
        "m": ("должен", "собирается", "планирует", "хочет", "обещал"),
        "f": ("должна", "собирается", "планирует", "хочет", "обещала"),
        "p": ("должны", "собираются", "планируют", "хотят", "обещали"),
    }
    third_imp = [("отправить", "отчёт", "отправит"), ("оплатить", "интернет", "оплатит"),
                 ("забрать", "посылку", "заберёт"), ("купить", "хлеб", "купит"),
                 ("позвонить", "маме", "позвонит"), ("подписать", "акт", "подпишет"),
                 ("проверить", "сервер", "проверит"), ("найти", "договор", "найдёт")]
    for s, g in third_subj:
        for inf, obj, fut in rng.sample(third_imp, 4):
            modal = third_modal[g]
            forms = [
                f"Пусть {s.lower() if s not in ('Петя', 'Маша') else s} {fut} {obj}",
                f"{s} {modal[0]} {inf} {obj}",
                f"{s} {modal[1]} {inf} {obj}",
                f"{s} {modal[2]} {inf} {obj}",
                f"{s} {modal[3]} {inf} {obj}",
                f"{s} {modal[4]} {inf} {obj}",
                f"{s} решил {inf} {obj}" if g == "m" else f"{s} решила {inf} {obj}" if g == "f" else f"{s} решили {inf} {obj}",
                f"{s} поручили {inf} {obj}",
                f"Ему нужно {inf} {obj}" if g == "m" else "Ей нужно " + inf + " " + obj if g == "f" else f"Им нужно {inf} {obj}",
            ]
            for form in forms:
                items.append(row("third_party", form, "peer", False, hard="hard_negative"))
    add("third_party", items)

    items = []
    past_subj = [("Я", "m"), ("Мы", "p"), ("Он", "m"), ("Она", "f"), ("Они", "p"),
                 ("Мама", "f"), ("Петя", "m"), ("Начальник", "m"), ("Курьер", "m"),
                 ("Клиент", "m"), ("Друг", "m"), ("Коллега", "m"), ("Брат", "m"),
                 ("Сестра", "f")]
    past_actions = [
        ("отправить", "отчёт", ("отправил", "отправила", "отправили")),
        ("оплатить", "интернет", ("оплатил", "оплатила", "оплатили")),
        ("купить", "хлеб", ("купил", "купила", "купили")),
        ("забрать", "посылку", ("забрал", "забрала", "забрали")),
        ("позвонить", "маме", ("позвонил", "позвонила", "позвонили")),
        ("сделать", "всё", ("сделал", "сделала", "сделали")),
        ("закончить", "задачу", ("закончил", "закончила", "закончили")),
        ("забронировать", "переговорную", ("забронировал", "забронировала", "забронировали")),
        ("подписать", "акт", ("подписал", "подписала", "подписали")),
        ("проверить", "сервер", ("проверил", "проверила", "проверили")),
        ("написать", "письмо", ("написал", "написала", "написали")),
        ("получить", "письмо", ("получил", "получила", "получили")),
    ]
    past_frames = ["Вчера {s} {v} {o}", "{s} уже {v} {o}", "{s} только что {v} {o}",
                   "{s} давно {v} {o}", "{s} {v} {o} вчера, всё готово"]
    for s, g in past_subj:
        for verb, obj, forms in rng.sample(past_actions, 4):
            v = forms[0] if g == "m" else forms[1] if g == "f" else forms[2]
            for f in rng.sample(past_frames, 2):
                items.append(row("past_report", f.format(s=s, v=v, o=obj), "peer", False))
    add("past_report", items)

    items = []
    unc_markers = ["Может,", "Может быть,", "Наверное,", "Возможно,", "Вроде",
                   "Попробую", "Если успею,", "Если получится,", "Если будет время,",
                   "Не уверен, что", "Скорее всего,", "Когда-нибудь", "Как-нибудь",
                   "Не знаю,", "Вроде бы"]
    unc_tails = ["завтра получится", "отправлю позже", "зайду", "куплю хлеб вечером",
                 "завтра сделаю", "собираюсь позвонить", "всё отправит", "приеду",
                 "оплачу", "разберусь", "проверю", "позвоню", "успею", "схожу",
                 "всё решится", "встретимся", "закончу", "сделаю завтра",
                 "напишу", "перезвоню", "заберу", "найду"]
    for m in unc_markers:
        for t in rng.sample(unc_tails, 3):
            text = f"{m} {t}".replace("  ", " ")
            items.append(row("uncertain", text, "peer", False,
                             hard="hard_negative" if m in ("Может,", "Наверное,", "Возможно,") else ""))
    add("uncertain", items)

    items = []
    neg_frames = ["Не {prep} {o}", "Не надо {inf} {o}", "Не нужно {inf} {o}",
                  "Не {prep} {o} сегодня", "Не {prep} {o} вообще", "Ничего не {prep}",
                  "Не {prep} {o}, пожалуйста", "Не вздумай {inf} {o}"]
    neg_v = [("покупай", "купить"), ("отправляй", "отправлять"), ("звони", "звонить"),
             ("оплачивай", "оплачивать"), ("проверяй", "проверять"), ("забирай", "забирать"),
             ("готовь", "готовить"), ("подписывай", "подписывать"), ("оформляй", "оформлять"),
             ("трогай", "трогать"), ("пиши", "писать"), ("отвечай", "отвечать"),
             ("заказывай", "заказывать"), ("буди", "будить")]
    for f in neg_frames:
        for prep, inf in rng.sample(neg_v, 6):
            for o in rng.sample(["хлеб", "отчёт", "интернет", "маме", "посылку",
                                 "сервер", "ужин", "акт", "пропуск", "документы",
                                 "цветы", "брата"], 3):
                items.append(row("negation", f.format(prep=prep, inf=inf, o=o), "peer", False))
    add("negation", items)

    items = [
        row("reminder_without_action", t, "peer", False, hard="hard_negative")
        for t in [
            "Не забудь, какой сегодня день", "Не забудь, что мы хотели обсудить",
            "Не забудь, кто обещал позвонить", "Не забудь, где лежат ключи",
            "Не забудь, когда у нас встреча", "Не забудь, зачем мы это делали",
            "Не забудь, сколько это стоит", "Не забудь, как его зовут",
            "Не забудь, что завтра выходной", "Не забудь, какой у неё номер",
            "Напомни, какой сегодня день", "Напомни, кто это сказал",
            "Напомни, где мы были", "Напомни, когда это было",
            "Напомни, сколько осталось", "Напомни, как это называется",
            "Не забудь, о чём мы говорили", "Не забудь, что он сказал",
        ]
    ]
    add("reminder_without_action", items)

    items = []
    sarc_frames = ["{a}, разбежался", "Ага, {b}", "Ну конечно, {c}", "Да, {d}",
                   "Ой, {e}", "Конечно, {f}", "Ага, {g} сейчас", "Ну да, {h}",
                   "{i}, размечтался", "Да-да, {j}", "Прямо {k}", "Вот сейчас {l} и побежал"]
    for f in sarc_frames:
        for _ in range(4):
            vals = {
                "a": _pick(rng, ["Ага", "Ну да", "Да", "Ой", "Конечно"]),
                "b": _pick(rng, ["щас", "конечно", "разбежался", "держи карман", "как же"]),
                "c": _pick(rng, ["мечтай", "размечтался", "сейчас", "ага", "жди"]),
                "d": _pick(rng, ["конечно, сейчас всё бросил", "сейчас всё сделаю", "мечтай", "жди"]),
                "e": _pick(rng, ["только этого не хватало", "конечно", "сейчас"]),
                "f": _pick(rng, ["три раза", "сейчас", "жди", "мечтай"]),
                "g": _pick(rng, ["всё бросил", "побежал", "сделал", "рассказывай"]),
                "h": _pick(rng, ["конечно", "размечтался", "сейчас"]),
                "i": _pick(rng, ["Ага", "Ну да", "Да", "Конечно"]),
                "j": _pick(rng, ["поверил", "конечно", "так я и сделал"]),
                "k": _pick(rng, ["сейчас", "завтра", "сейчас всё бросил"]),
                "l": _pick(rng, ["всё бросил", "всё сделал", "побежал"]),
            }
            items.append(row("sarcasm", f.format(**vals), "peer", False,
                             hard="hard_negative" if "разбежался" in f or "мечтай" in f else ""))
    add("sarcasm", items)

    items = [
        row("discourse_formula", t, "peer", False,
            hard="hard_negative" if i % 4 == 0 else "")
        for i, t in enumerate([
            "Представь себе", "Сделай милость", "Будь добр", "Будь любезен",
            "Короче, расскажи", "Слушай, а как дела", "Знаешь, что я думаю",
            "Если честно, я устал", "Как сказать...", "Кстати, привет",
            "Слушай, а что нового", "Ну, ты понял", "В общем, как-то так",
            "Так вот, значит", "И вот что интересно", "Кстати, ты знал",
            "Честно говоря, не знаю", "На самом деле всё хорошо", "В принципе, нормально",
            "Короче, всё как обычно", "Ну что, погнали?", "Ладно, поехали",
            "Ок, договорились", "Хорошо, понял", "Давай, пока", "Спасибо, что выслушал",
            "Скажи честно, как думаешь", "Слушай, ну что ты", "Ну вот так",
            "Вот такие дела", "Как-то так", "Всё, я пошёл", "Ну ладно, до связи",
            "Смотри, что я нашёл", "Знаешь, кто это", "Представь ситуацию",
            "Можешь себе представить", "Вот это поворот", "Ну ты понял, да",
        ])
    ]
    add("discourse_formula", items)

    items = [
        row("context_reaction", t, "peer", False)
        for t in ["Хорошо", "Ок", "Окей", "Ладно", "Понял", "Поняла", "Принято",
                  "Да", "Нет", "Ага", "Угу", "Спасибо", "Спасибо большое",
                  "Благодарю", "Пожалуйста", "Извини", "Прости", "Не за что",
                  "Давай", "Договорились", "Подтверждаю", "Согласен", "Согласна",
                  "Подходит", "Верно", "Точно", "Ясно", "Хорошо, спасибо",
                  "Ок, понял", "Ладно, договорились"]
    ]
    add("context_reaction", items)
    return cats


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=DATA)
    parser.add_argument("--seed", type=int, default=25771)
    parser.add_argument("--size", type=int, default=1200)
    parser.add_argument("--tag", default="holdout")
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    train_path = DATA / "train.jsonl"
    dev_path = DATA / "dev.jsonl"
    known = set()
    for path in (train_path, dev_path):
        if path.is_file():
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    known.add(norm(json.loads(line)["text"]))
    rng = random.Random(args.seed)
    pools = build_pools(rng)
    # Round-robin across categories, randomising within each category.
    names = list(pools)
    rng.shuffle(names)
    pointers = {name: 0 for name in names}
    lists = {}
    for name in names:
        rows = [dict(item) for item in pools[name]]
        rng.shuffle(rows)
        lists[name] = rows

    def grams(text):
        value = " " + norm(text) + " "
        return {value[i:i + 5] for i in range(max(0, len(value) - 4))}

    def jaccard(a, b):
        if not a or not b:
            return 0.0
        return len(a & b) / len(a | b)

    known_texts = []
    for path in (train_path, dev_path):
        if path.is_file():
            known_texts.extend(json.loads(line)["text"] for line in
                               path.read_text(encoding="utf-8").splitlines() if line.strip())
    known_grams = [(grams(t), len(norm(t))) for t in known_texts]
    chosen = []
    chosen_grams = []
    max_sim = 0.0
    progress = True
    near_rejected = 0
    while progress and len(chosen) < args.size:
        progress = False
        for name in names:
            while pointers[name] < len(lists[name]):
                item = lists[name][pointers[name]]
                pointers[name] += 1
                key = norm(item["text"])
                if not key or key in known:
                    continue
                g = grams(item["text"])
                length = len(key)
                best = 0.0
                for other, other_len in known_grams:
                    if abs(other_len - length) > 26:
                        continue
                    score = jaccard(g, other)
                    if score > best:
                        best = score
                        if best >= 0.8:
                            break
                if best < 0.8:
                    for other, other_len in chosen_grams:
                        if abs(other_len - length) > 26:
                            continue
                        score = jaccard(g, other)
                        if score > best:
                            best = score
                            if best >= 0.8:
                                break
                if best >= 0.8:
                    near_rejected += 1
                    continue
                known.add(key)
                chosen.append(item)
                chosen_grams.append((g, length))
                if best > max_sim:
                    max_sim = best
                progress = True
                break
            if len(chosen) >= args.size:
                break
    if len(chosen) < args.size:
        raise SystemExit(f"Not enough unique non-duplicate holdout examples: {len(chosen)} < {args.size}")
    near = 0
    # Deterministic shuffle of final mixture while keeping all categories.
    rng.shuffle(chosen)
    for i, item in enumerate(chosen, 1):
        item["id"] = f"HO-{i:05d}"
        item["split"] = args.tag
        item["group"] = item["category"]
    path = args.output_dir / f"{args.tag}.jsonl"
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False, sort_keys=True) for r in chosen) + "\n",
                    encoding="utf-8", newline="\n")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    categories = {}
    const = {"task": 0, "ignore": 0}
    for item in chosen:
        categories[item["category"]] = categories.get(item["category"], 0) + 1
        const["task" if item["expected_task"] else "ignore"] += 1
    manifest = {
        "format": 1, "version": "2.5.7 RC", "split": args.tag,
        "file": path.name, "sha256": digest, "rows": len(chosen),
        "seed": args.seed, "size": args.size, "categories": categories,
        "labels": const, "unique_normalised": len({norm(r["text"]) for r in chosen}),
        "exact_overlap_with_train_dev": 0,
        "near_duplicate_threshold_character_5gram_jaccard": 0.8,
        "near_duplicates_vs_train_dev": near,
        "near_rejected_candidates": near_rejected,
        "max_similarity_vs_train_dev": round(max_sim, 4),
        "frozen_before_final_testing": True,
        "used_for_rule_or_threshold_tuning": False,
        "synthetic_only": True,
        "reference_train_sha256": hashlib.sha256(train_path.read_bytes()).hexdigest() if train_path.is_file() else None,
        "reference_dev_sha256": hashlib.sha256(dev_path.read_bytes()).hexdigest() if dev_path.is_file() else None,
    }
    manifest_path = args.output_dir / f"{args.tag}_manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                             encoding="utf-8", newline="\n")
    print(json.dumps({"path": str(path), "sha256": digest, "rows": len(chosen),
                      "labels": const, "near_duplicates": near,
                      "max_similarity": round(max_sim, 4),
                      "categories": len(categories)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
