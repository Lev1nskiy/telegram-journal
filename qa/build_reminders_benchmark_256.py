"""Deterministic synthetic benchmark corpus for Telegram Journal 2.5.6 RC.

Only invented/unpersonal data is generated.  Every file has the required
development / calibration / validation / held-out split and the corpus is
reproducible byte-for-byte from this script.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
import argparse
import hashlib
import json
import random

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "qa" / "corpus256"
SPLITS = ("development", "calibration", "validation", "held-out")
STAMP = int(datetime(2026, 12, 1, 10, 0, 0).timestamp())  # generator metadata only


def split_for(index):
    return SPLITS[index % len(SPLITS)]


def write_jsonl(path, rows):
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows),
        encoding="utf-8",
        newline="\n",
    )


def lint_unique(rows, field="text", key=("role", "text")):
    seen = {}
    for row in rows:
        value = tuple(row.get(k) for k in key) if len(key) > 1 else row[field]
        if value in seen:
            raise ValueError(f"duplicate corpus text {value!r} in {seen[value]} and {row['id']}")
        seen[value] = row["id"]


# --------------------------------------------------------------------------
# Labeled examples: 4016 rows (>= 3000 required)
# --------------------------------------------------------------------------
def build_labeled():
    rows = []

    def emit(category, count, role, templates, label, executor=None, extra=None):
        if count % 4:
            raise ValueError("count must balance across 4 splits")
        used = set()
        template_count = len(templates)
        for i in range(count):
            t_index = i % template_count
            variant = i // template_count
            # Each template family lives in one split (no train/test leakage).
            split = split_for(t_index)
            template = templates[t_index]
            role_value = role if isinstance(role, str) else role[variant % len(role)]
            text = template(variant, role_value)
            key = (role_value, text)
            bump = 0
            while key in used:
                bump += 1
                text = template(variant + bump * 17 + 1, role_value)
                key = (role_value, text)
                if bump > 80:
                    raise ValueError(f"not enough variants for {category}/{t_index}: {text!r}")
            used.add(key)
            row = {
                "id": f"LAB-{category.upper()}-{i+1:04d}",
                "split": split,
                "group": f"{category}:{t_index}",
                "category": category,
                "role": role_value,
                "text": text,
                "expected_label": label,
                "expected_task": label == "task",
                "expected_executor": executor,
            }
            if extra:
                row.update(extra(text, role_value, variant, template))
            rows.append(row)

    punctuation = ["", ".", "!", ", пожалуйста"]
    polite_prefix = ["", "Пожалуйста, ", "Слушай, ", "Будь добр, "]
    time_suffix = [
        "", " завтра", " сегодня вечером", " через два часа", " завтра в 15:00",
        " до пятницы", " после обеда", " в понедельник", " к 18:00", " через час",
        " завтра утром", " в пятницу в 17:00",
    ]
    verb_objects = [
        ("Проверь", "проверить", "сервер"), ("Отправь", "отправить", "документы"),
        ("Подготовь", "подготовить", "презентацию"), ("Сделай", "сделать", "отчёт"),
        ("Купи", "купить", "молоко"), ("Забери", "забрать", "посылку"),
        ("Оплати", "оплатить", "интернет"), ("Позвони", "позвонить", "преподавателю"),
        ("Напиши", "написать", "коллеге"), ("Пришли", "прислать", "файл"),
        ("Передай", "передать", "договор"), ("Собери", "собрать", "шкаф"),
        ("Исправь", "исправить", "ошибку"), ("Загрузи", "загрузить", "таблицу"),
        ("Подпиши", "подписать", "акт"), ("Проверь", "проверить", "смету"),
        ("Отправь", "отправить", "счёт"), ("Подготовь", "подготовить", "договор"),
        ("Купи", "купить", "продукты"), ("Забери", "забрать", "документы"),
    ]

    # Direct peer instructions/requests: 800
    direct_templates = []
    for tnum in range(20):
        def make(v, role, tnum=tnum):
            verb, inf, obj = verb_objects[(v + tnum) % len(verb_objects)]
            low = verb[:1].lower() + verb[1:]
            suffix = time_suffix[((v // len(verb_objects)) + tnum) % len(time_suffix)]
            end = punctuation[((v // 7) + tnum) % len(punctuation)]
            kind = tnum
            if kind == 0:
                return f"{verb} {obj}{suffix}{end}"
            if kind == 1:
                return f"Пожалуйста, {low} {obj}{suffix}{end}"
            if kind == 2:
                return f"Слушай, {low} {obj}{suffix}{end}"
            if kind == 3:
                return f"Будь добр, {low} {obj}{suffix}{end}"
            if kind == 4:
                return f"Не мог бы ты {inf} {obj}{suffix}?"
            if kind == 5:
                return f"Сможешь {inf} {obj}{suffix}?"
            if kind == 6:
                return f"Ты не мог бы {inf} {obj}{suffix}?"
            if kind == 7:
                return f"Можешь {inf} {obj}{suffix}?"
            if kind == 8:
                return f"Будь добра, {low} {obj}{suffix}{end}"
            if kind == 9:
                return f"Напомни мне {inf} {obj}{suffix}{end}"
            if kind == 10:
                return f"Не забудь {inf} {obj}{suffix}{end}"
            if kind == 11:
                return f"Пж не забудь {inf} {obj}{suffix}{end}"
            if kind == 12:
                return f"Не могла бы ты {inf} {obj}{suffix}?"
            if kind == 13:
                return f"Не могли бы вы {inf} {obj}{suffix}?"
            if kind == 14:
                return f"Мог бы ты {inf} {obj}{suffix}?"
            if kind == 15:
                return f"Ты сможешь {inf} {obj}{suffix}?"
            if kind == 16:
                return f"Пожалуйста, не забудь {inf} {obj}{suffix}{end}"
            if kind == 17:
                return f"Слушай, не забудь {inf} {obj}{suffix}{end}"
            if kind == 18:
                return f"Напомни, пожалуйста, {inf} {obj}{suffix}{end}"
            return f"Будь так добра, {low} {obj}{suffix}{end}"
        direct_templates.append(make)
    emit("direct_task", 800, "peer", direct_templates, "task")

    # Deferred explicit instructions: 500
    deferred_pairs = [
        ("отправь", "отправить", "презентацию"),
        ("подготовь", "подготовить", "договор"),
        ("проверь", "проверить", "сервер"),
        ("оплати", "оплатить", "интернет"),
        ("забери", "забрать", "посылку"),
        ("позвони", "позвонить", "преподавателю"),
        ("напиши", "написать", "отчёт"),
        ("подпиши", "подписать", "акт"),
        ("сдай", "сдать", "документы"),
        ("исправь", "исправить", "ошибку"),
        ("собери", "собрать", "шкаф"),
        ("загрузи", "загрузить", "таблицу"),
        ("проверь", "проверить", "смету"),
        ("отправь", "отправить", "счёт"),
        ("купи", "купить", "продукты"),
        ("пришли", "прислать", "файл"),
        ("передай", "передать", "договор"),
        ("сделай", "сделать", "отчёт"),
        ("подготовь", "подготовить", "презентацию"),
        ("оплати", "оплатить", "счёт"),
    ]
    deferred_days = ["завтра", "послезавтра", "в понедельник", "в пятницу", "на следующей неделе"]
    deferred_clocks = ["", " в 15:00", " к 18:00", " утром", " вечером", " после обеда"]
    deferred_prefixes = ["", "Пожалуйста, ", "Слушай, ", "Кстати, ", "Ну, "]

    def deferred_marker(kind, day, clock, imp, inf, obj):
        if kind == 0:
            return f"{day} {imp} {obj}{clock}"
        if kind == 1:
            return f"Не забудь {day} {inf} {obj}{clock}"
        if kind == 2:
            return f"Напомни мне {day} {inf} {obj}{clock}"
        return f"{day} до 12 {imp} {obj}{clock}"

    deferred_templates = []
    for idx in range(20):
        def make_deferred(v, role, idx=idx):
            t = idx % 4
            prefix = deferred_prefixes[idx // 4]
            imp, inf, obj = deferred_pairs[v % len(deferred_pairs)]
            day = deferred_days[(v // len(deferred_pairs)) % len(deferred_days)]
            clock = deferred_clocks[(v // 2 + idx) % len(deferred_clocks)]
            base = deferred_marker(t, day, clock, imp, inf, obj)
            return prefix + base
        deferred_templates.append(make_deferred)
    emit("deferred_task", 500, "peer", deferred_templates, "task")

    # Owner commitments: 400
    owner_pairs = [
        ("отправлю", "отчёт"), ("подготовлю", "договор"), ("проверю", "сервер"),
        ("оплачу", "интернет"), ("позвоню", "преподавателю"), ("заберу", "посылку"),
        ("пришлю", "документы"), ("сделаю", "презентацию"), ("подпишу", "акт"),
        ("соберу", "шкаф"), ("исправлю", "ошибку"), ("загружу", "таблицу"),
    ]
    owner_times = [
        "завтра", "сегодня вечером", "через час", "через два часа", "в пятницу",
        "до пятницы", "в понедельник", "завтра в 15:00", "после обеда",
        "завтра утром", "на следующей неделе", "в 18:00",
    ]

    owner_inf = {
        "отправлю": "отправить", "подготовлю": "подготовить", "проверю": "проверить",
        "оплачу": "оплатить", "позвоню": "позвонить", "заберу": "забрать",
        "пришлю": "прислать", "сделаю": "сделать", "подпишу": "подписать",
        "соберу": "собрать", "исправлю": "исправить", "загружу": "загрузить",
    }

    def owner_frame(kind, when, verb, obj):
        inf = owner_inf[verb]
        frames = [
            f"Я {when} {verb} {obj}",
            f"{when.capitalize()} точно {verb} {obj}",
            f"Я {when} {verb} {obj}, обещаю",
            f"Я обещаю {inf} {obj} {when}",
            f"Мне бы не забыть {inf} {obj} {when}",
            f"Мне ещё предстоит {inf} {obj} {when}",
            f"Я {when} {verb} {obj} — точно",
            f"Я точно {when} {verb} {obj}",
            f"Я {when} обязательно {verb} {obj}",
            f"{when.capitalize()} я {verb} {obj}",
            f"Я {verb} {obj} {when}, без вопросов",
            f"Ладно, я {when} {verb} {obj}",
            f"Короче, я {when} {verb} {obj}",
            f"Слушай, я {when} {verb} {obj}",
            f"Я {when} непременно {verb} {obj}",
            f"Я обещаю {when} {inf} {obj}",
        ]
        return frames[kind % len(frames)]

    owner_templates = []
    for idx in range(16):
        def make_owner(v, role, idx=idx):
            verb, obj = owner_pairs[v % len(owner_pairs)]
            when = owner_times[(v // len(owner_pairs)) % len(owner_times)]
            return owner_frame(idx, when, verb, obj)
        owner_templates.append(make_owner)
    emit("owner_commitment", 400, "owner", owner_templates, "task")

    # Casual conversation negative: 648
    casual_bases = [
        "Сегодня отличная погода", "Вчера мы гуляли в парке", "Сейчас работаем",
        "Мы уже едем", "Пытаемся", "Живем понемногу", "Какой приятный вечер",
        "Всё хорошо", "Дождь идёт", "На улице холодно", "Я читаю книгу",
        "Я люблю мороженое", "У меня три кота", "Мы пришли в музей",
        "Вы пришли на встречу", "Мы такое любим", "Весь вечер снег сыплет у дома",
        "Сейчас будем обедать", "Понемногу стараемся", "Пьём чай",
        "Смотрим фильм", "Купили молоко вчера", "Он пришёл домой",
        "Мы уже поужинали", "Всё получилось", "Нам дождя налило, весь вечер лил",
        "С утра пришли строители", "Нас встретил кладовщик", "Вода прибыла к шлюзу",
        "Погода шепчет", "Время летит", "Дети играют во дворе",
        "Мы договорились, но отменили встречу", "Он сказал, что придёт позже",
        "Мы вчера ходили в кино", "Сегодня много дел", "Отдыхаем дома",
        "Ждём гостей", "Готовим ужин", "Читаем новости", "Слушаем музыку",
        "На выходных было тепло", "В городе пробки", "Поезд опоздал",
        "Автобус пришёл вовремя", "Всё идёт по плану", "Уже поздно",
        "Скоро отпуск", "Суббота прошла спокойно", "Вечер удался",
        "Утро началось рано", "Мы вернулись из поездки", "Дорога заняла час",
        "В кафе было уютно", "Обед был вкусный", "Чай остыл",
        "Книга интересная", "Фильм длинный", "Концерт понравился",
        "Выставка открылась вчера", "Мы опоздали на автобус", "Погода испортилась",
        "Ветер усилился", "Снег растаял", "Весна пришла",
        "Лето будет жарким", "Осень красивая", "Зима снежная",
        "Настроение отличное", "Самочувствие нормальное", "Сил хватает",
        "Работаем потихоньку", "Учимся новому", "Читаем инструкцию",
        "Прошивка обновилась", "Телефон заряжается", "Компьютер шумит",
        "Интернет работает", "Свет мигает", "Кран подтекает",
        "Дверь скрипит", "Окно открыто", "Стул стоит у стола",
        "Книга лежит на полке", "Чашка на столе", "Кот спит на диване",
        "Собака гуляет во дворе", "Птицы поют", "Листья падают",
        "Мы приготовили ужин", "Он купил билеты вчера", "Она написала письмо",
        "Они вернулись домой", "Я уже отправил отчёт", "Он должен отправить документ",
        "Она сказала, что устала", "Мы посмотрели фильм", "Я всё понял",
    ]
    casual_prefix = ["", "Ну, ", "Короче, ", "Слушай, ", "Так, "]
    casual_suffix = ["", ".", " 🙂", ", всё хорошо"]

    def casual(v, role):
        base = casual_bases[v % len(casual_bases)]
        prefix = casual_prefix[(v // len(casual_bases) + v) % len(casual_prefix)]
        suffix = casual_suffix[(v // 7) % len(casual_suffix)]
        if prefix == "Сегодня " and base.startswith("Сегодня"):
            prefix = ""
        return (prefix + base[:1].lower() + base[1:] if prefix and base[:1].isupper() else prefix + base) + suffix

    casual_templates = [lambda v, role, k=k: casual(v + k * 5, role) for k in range(18)]
    emit("casual_negative", 648, ("peer", "owner"), casual_templates, "ignore")

    # Greetings / wishes / jokes / sarcasm: 352
    social_bases = [
        "Привет", "Доброе утро", "Добрый день", "Добрый вечер", "Спокойной ночи",
        "Хорошего дня", "Удачного дня", "Спасибо большое", "Пожалуйста",
        "Как дела?", "Ты молодец", "С днём рождения", "Удачи", "Счастливо",
        "До связи", "До встречи", "Люблю тебя", "Спасибо за помощь",
        "Хороших выходных", "Приятного аппетита", "Береги себя",
        "Одевайся теплее", "Купи себе мозги", "Не мёрзни", "Хорошего рабочего дня, солнце",
        "Да конечно, щас всё брошу и побегу", "Ага щас, разбежался",
        "Шутка", "Ха-ха, смешно", "Представь себе", "Скажи честно",
        "Ну ты даёшь", "Отстань уже", "Да пошло оно нахуй",
        "Сходи нахуй", "Катись к черту", "Проваливай нафиг",
        "Ты чего такой серьёзный?", "Вот бы нам этак 😅",
        "Ладно, кушайте и отдыхайте", "Выпусти пар", "Сохраняй спокойствие",
        "Сними розовые очки", "Надень что-нибудь потеплее", "Ищи ветра в поле",
        "Разуй глаза", "Выздоравливай", "Цалуй в носик", "Секс и рок-н-ролл",
    ]

    def social(v, role):
        base = social_bases[v % len(social_bases)]
        prefix = ["", "Ну ", "Ой, ", "Эх, "][(v // len(social_bases)) % 4]
        suffix = ["", "!!", " 🙂", "!"][(v // 5) % 4]
        if base.endswith(("?", "!")):
            suffix = ["", " 🙂"][v % 2]
        return prefix + base + suffix

    social_templates = [lambda v, role, k=k: social(v + k * 3, role) for k in range(16)]
    emit("greeting_wish_joke", 352, ("peer", "owner"), social_templates, "ignore")

    # Immediate local requests: 300
    immediate_bases = [
        "Дай ссылку", "Дай наушники", "Дай номер", "Дай телефон", "Дай ключ",
        "Дай ручку", "Дай стакан", "Подай соль", "Передай перец", "Передай салфетку",
        "Открой окно", "Закрой дверь", "Открой форточку", "Включи свет",
        "Погаси свет", "Выключи лампу", "Принеси воды", "Принеси стакан",
        "Передай соль", "Подай воду", "Брось все", "Езжай домой",
        "Поёшь пойди", "Стельки вынямывай", "Отметь на истории",
        "Ты мне напиши сколько скинуть и куда", "Дай номер и на какой банк кидать",
        "но скажите скок скинуть", "Ну закинь что как делать",
        "выздоравливай брат", "Секс и рок-н-ролл. Цалуй в носик",
        "Иди спать", "Пойди поешь",
        "Дай зарядку", "Подай тарелку", "Закрой окно", "Включи чайник",
        "Передай пульт", "Принеси салфетку", "Подай ложку", "Закрой форточку",
    ]
    imm_prefix = ["", "Слушай, ", "Пожалуйста, ", "Ну, "]
    imm_suffix = ["", ".", ", пожалуйста", "!"]

    def immediate(v, role, idx):
        gid = v * 10 + idx
        base = immediate_bases[gid % len(immediate_bases)]
        prefix = imm_prefix[(gid // len(immediate_bases)) % len(imm_prefix)]
        suffix = imm_suffix[(gid // (len(immediate_bases) * len(imm_prefix))) % len(imm_suffix)]
        return prefix + base + suffix

    imm_templates = [lambda v, role, k=k: immediate(v, role, k) for k in range(10)]
    emit("immediate_negative", 300, "peer", imm_templates, "ignore")

    # Question / information requests: 252
    question_bases = [
        "Как дела?", "Что делаешь?", "Где встречаемся?", "Куда идём?", "Когда домой?",
        "Зачем звонишь?", "Почему молчишь?", "Что нового?", "Кто это?",
        "Сколько скинуть?", "Сколько времени?", "Как проходит день?",
        "Ты где?", "Ты когда вернёшься?", "Ты уже поел?", "Ты дома?",
        "Как лучше сделать?", "Что посоветуешь?", "Куда поехать летом?",
        "Как тебе фильм?", "Ты видел новости?", "Что думаешь об этом?",
        "Сколько стоит билет?", "Когда начало?", "Где находится кафе?",
        "Где ключи?", "Ты уже дома?", "Ты сегодня работаешь?",
        "Как думаешь, стоит ли?", "Что там происходит?",
    ]

    def question(v, role, idx):
        gid = v * 10 + idx
        base = question_bases[gid % len(question_bases)]
        prefix = ["", "Слушай, ", "Скажи, ", "Ну, ", "Кстати, ", "Короче, ", "Интересно, ", "Привет, "][
            (gid // len(question_bases)) % 8
        ]
        return prefix + base

    question_templates = [lambda v, role, k=k: question(v, role, k) for k in range(10)]
    emit("question_negative", 224, ("peer", "owner"), question_templates, "ignore")

    # Uncertain / hypothetical / quotes: 300
    uncertain_bases = [
        "Если бы завтра сделали отчёт", "Может быть, когда-нибудь сходим",
        "Может, завтра сделаю", "Наверное, позвоню", "Возможно, отправлю",
        "Наверное, завтра сделаю", "Я бы проверил, если было время",
        "Хз, подумаю ещё", "Фиг знает, подумаю потом", "Как-нибудь разберусь",
        "Посмотрим, что получится", "Не обещаю, но закажу тестовый датчик завтра",
        "Не обещаю купить молоко", "Пока не решил, позвоню ли",
        "Я сказал ему: купи хлеб", "Он сказал: забери документы",
        "Мама попросила: позвони врачу", "В фильме сказали: перезапусти сервер завтра",
        "В книге написали: отправь письмо проверь архив", "Цитата: отправь отчёт завтра",
        "Он сказал: «Мне нужно, чтобы ты подготовил отчёт»",
        "Если бы я купил продукты и оплатил интернет", "Если отправлю договор и оплачу счёт",
        "Если сможем, закажем билеты и оплатим гостиницу", "Сделай презентацию, шутка",
        "Шутка, купи молоко", "Представь себе", "Скажи честно",
        "Да конечно, щас всё брошу и побегу", "Я бы на твоём месте позвонил",
        "Убей меня этим отчётом", "Не надо завтра звонить",
        "Сомневаюсь, что отправлю документы", "Боюсь, что завтра сломаю сервер",
        "Мне не нужно, чтобы ты подготовил отчёт", "Если бы ты подготовил отчёт",
        "Не покупай молоко", "Не отправляй отчёт", "Не звони мне завтра",
        "Вчера я отправил отчёт", "Я уже отправил документы", "Она уже позвонила",
        "Мы посмотрели презентацию", "Он пришёл на встречу", "Договорились вчера",
    ]

    def uncertain(v, role, idx):
        gid = v * 12 + idx
        base = uncertain_bases[gid % len(uncertain_bases)]
        prefix = ["", "Ну, ", "Слушай, ", "Короче, ", "Кстати, ", "Значит, ", "Так, ", "Просто, "][
            (gid // len(uncertain_bases)) % 8
        ]
        if base.startswith(("Он сказал", "Мама попросила", "В фильме", "В книге", "Цитата:")):
            prefix = ""
        return prefix + base

    uncertain_templates = [lambda v, role, k=k: uncertain(v, role, k) for k in range(12)]
    emit("uncertain_quote_negative", 300, ("peer", "owner"), uncertain_templates, "ignore")

    # Third-party obligations (not owner tasks): 252
    third_people = ["он", "она", "они", "Петя", "Вася"]
    third_actions = [
        ("отправить", "документы"), ("проверить", "сервер"), ("подготовить", "отчёт"),
        ("позвонить", "клиенту"), ("оплатить", "счёт"), ("забрать", "заказ"),
        ("подписать", "договор"), ("исправить", "ошибку"),
    ]
    third_prefix = ["", "Кстати, ", "Слушай, ", "Ну, ", "Сегодня ", "Завтра ", "Вечером ", "Сейчас "]

    def third_party(v, role, idx):
        gid = v * 10 + idx
        prefix = third_prefix[gid % len(third_prefix)]
        rest = gid // len(third_prefix)
        person = third_people[rest % len(third_people)]
        action, obj = third_actions[(rest // len(third_people)) % len(third_actions)]
        if person == "он":
            modal = "должен"
        elif person == "она":
            modal = "должна"
        elif person == "они":
            modal = "должны"
        else:
            modal = "должен"
        text = f"{prefix}{person} {modal} {action} {obj}"
        return text[:1].upper() + text[1:]

    third_templates = [lambda v, role, k=k: third_party(v, role, k) for k in range(10)]
    emit("third_party_negative", 252, ("peer", "owner"), third_templates, "ignore")

    # Counterpart commitments/delegations: 200
    counterpart_actions = [
        ("отправлю", "документы"), ("подготовлю", "отчёт"), ("проверю", "сервер"),
        ("оплачу", "интернет"), ("позвоню", "маме"), ("заберу", "посылку"),
        ("пришлю", "файл"), ("сделаю", "презентацию"),
    ]
    counterpart_imperatives = [
        ("Отправь", "документы"), ("Проверь", "сервер"), ("Подготовь", "отчёт"),
        ("Оплати", "интернет"), ("Позвони", "маме"), ("Забери", "посылку"),
        ("Пришли", "файл"), ("Сделай", "презентацию"),
    ]
    counterpart_times = ["завтра", "сегодня вечером", "через час", "в пятницу", "до пятницы", "в понедельник"]
    counterpart_prefix = ["", "Кстати, ", "Слушай, ", "Ну, ", "Короче, ", "Честно, ", "Скоро, ", "Так, "]

    def counterpart(v, role, idx):
        gid = v * 10 + idx
        prefix = counterpart_prefix[(gid // 48) % len(counterpart_prefix)]
        action_idx = gid % 8
        time_idx = (gid // 8) % 6
        if role == "peer":
            verb, obj = counterpart_actions[action_idx]
            when = counterpart_times[time_idx]
            return f"{prefix}Я {when} {verb} {obj}"
        verb_imp, obj = counterpart_imperatives[action_idx]
        when = ["", " завтра", " вечером", " в пятницу", " сегодня", " через час"][time_idx]
        return f"{prefix}{verb_imp} {obj}{when}"

    counterpart_templates = [lambda v, role, k=k: counterpart(v, role, k) for k in range(10)]
    emit("counterpart_negative", 200, ("peer", "owner"), counterpart_templates, "ignore")

    # Joint plans: deferred/silent candidates, not auto-created owner tasks
    joint_bases = [
        "Давай завтра созвонимся", "Давай завтра созвонимся в 18:00",
        "Встретимся в пятницу в 18:00", "Давай закажем билеты на субботу",
        "Нам нужно подготовить презентацию до среды",
        "Мы договорились вместе проверить смету завтра",
        "Мы договорились вместе обсудить план завтра",
        "Давай на следующей неделе обсудим проект",
        "Давай в понедельник встретимся в 15:00",
        "Мы договорились вместе подготовить отчёт до пятницы",
    ]

    def joint(v, role, idx):
        base = joint_bases[v % len(joint_bases)]
        prefix = ["", "Слушай, ", "Ну, ", "Кстати, "][idx % 4]
        return prefix + (base[:1].lower() + base[1:] if prefix and base.startswith("Давай") else base)

    joint_templates = [lambda v, role, k=k: joint(v, role, k) for k in range(4)]
    emit("joint_defer", 40, "peer", joint_templates, "defer")

    if len(rows) < 3000:
        raise ValueError("fewer than 3000 labeled examples")
    lint_unique(rows, key=("role", "text"))
    return rows


# --------------------------------------------------------------------------
# Contrast pairs: 300 pairs (600 texts)
# --------------------------------------------------------------------------
def build_contrast():
    negative_pool = [
        "Дай ссылку", "Дай наушники", "Дай номер", "Передай соль", "Погаси свет",
        "Открой окно", "Принеси воды", "выздоравливай брат", "Езжай домой",
        "Поёшь пойди", "Отметь на истории", "Брось все", "Давай",
        "Я займусь этим вопросом", "Может, завтра сделаю", "Если бы завтра сделали отчёт",
        "Не надо завтра звонить", "Он должен отправить документы", "Я уже отправил отчёт",
        "Я читаю книгу", "Сегодня отличная погода", "Как дела?",
        "Я завтра пришлю документы", "Я займусь этим", "Да конечно, щас всё брошу и побегу",
        "Убей меня этим отчётом", "Купи себе мозги", "Доброе утро", "Спокойной ночи",
        "Сколько скинуть?",
    ]
    positive_pool = [
        "Завтра до 12 пришли мне ссылку на готовый отчёт",
        "Завтра до 12 пришли мне документы по проекту",
        "Я завтра отправлю отчёт", "Не забудь завтра написать преподавателю",
        "Я подготовлю договор и отправлю его до пятницы", "Я завтра отправлю документы",
        "Пришли документы завтра", "Я завтра пришлю документы",
        "Пришли мне документы завтра", "Купи молоко", "Проверь сервер",
        "Завтра нужно отправить презентацию", "Напомни мне завтра проверить сервер",
        "Сможешь отправить файл завтра?", "Пожалуйста, подготовь отчёт к пятнице",
        "Завтра в 15:00 отправь документы", "Через два часа проверь сервер",
        "Я завтра проверю сервер", "Я завтра оплачу интернет", "Я завтра позвоню преподавателю",
        "Завтра до 12 пришли мне отчёт", "К пятнице подготовь договор",
        "После обеда отправь документы", "Сегодня вечером проверь сервер",
        "Завтра утром позвони врачу", "Через час отправь отчёт",
        "В пятницу в 17:00 подпиши акт", "На следующей неделе подготовь смету",
        "Завтра проверь оплату", "Пожалуйста, завтра отправь письмо",
    ]
    rows = []
    for i in range(300):
        n_idx = (i * 7) % len(negative_pool)
        p_idx = (i * 5 + i // len(negative_pool)) % len(positive_pool)
        # vary positive time/object deterministically to avoid duplicate texts
        suffix_cycle = ["", " (проверка)"]
        neg = negative_pool[n_idx]
        pos = positive_pool[p_idx]
        # use unique modifiers only where grammar permits; otherwise select
        # distinct blueprint combination by index quotient
        if i >= 300:
            break
        # Build from template variants with explicit subject/time/object slots
        neg_template = [
            lambda k: f"Дай {'ссылку' if k%3==0 else 'наушники' if k%3==1 else 'номер'}",
            lambda k: f"Я займусь этим вопросом" + ["", " потом", " скоро"][k%3],
            lambda k: f"Может, {['завтра','позже','потом'][k%3]} сделаю",
            lambda k: f"Он должен {['отправить документы','проверить сервер','оплатить счёт'][k%3]}",
            lambda k: f"Если бы {['завтра','в пятницу','вечером'][k%3]} сделали отчёт",
            lambda k: f"Не надо {['завтра звонить','сегодня писать','вечером идти'][k%3]}",
            lambda k: f"Сегодня {['отличная погода','спокойный вечер','хорошее настроение'][k%3]}",
            lambda k: f"Я уже {['отправил отчёт','проверил сервер','оплатил интернет'][k%3]}",
            lambda k: f"Доброе {['утро','утро, люблю','день'][k%3]}",
            lambda k: f"Я завтра {['пришлю документы','отправлю отчёт','позвоню маме'][k%3]}" ,
        ][i % 10](i)
        # For blueprint 9 (owner commitment?) role owner makes it positive; contrast
        # pairs use role peer when the negative is counterpart commitment.
        neg_role = "peer"
        if i % 10 == 9:
            neg = f"Я завтра {['пришлю документы','отправлю отчёт','позвоню маме'][i%3]}"
            pos = ["Завтра пришли документы", "Завтра отправь отчёт", "Завтра позвони маме"][i % 3] + f" (вариант {i//10+1})"
        else:
            pos = [
                f"Завтра до 12 пришли мне {['ссылку на отчёт','документы по проекту','файл с данными'][i%3]}",
                f"Я завтра {['отправлю отчёт','проверю сервер','оплачу интернет'][i%3]}",
                f"Завтра {['в 15:00','к 18:00','утром'][i%3]} {['отправь документы','проверь сервер','подпиши акт'][i%3]}",
                f"Напомни мне завтра {['проверить сервер','оплатить счёт','позвонить врачу'][i%3]}",
                f"Через {['два часа','три часа','день'][i%3]} {['проверь сервер','отправь отчёт','забери посылку'][i%3]}",
            ][i % 5] + f" (пара {i//10+1})"
        # Role of positive: owner commitments only when starts with Я
        pos_role = "owner" if pos.startswith("Я ") else "peer"
        row = {
            "id": f"CON-{i+1:04d}", "split": split_for(i // 10), "group": f"contrast:{i%10}",
            "negative": {"role": neg_role, "text": neg},
            "positive": {"role": pos_role, "text": pos},
        }
        rows.append(row)
    if len(rows) != 300:
        raise ValueError("contrast count")
    return rows


# --------------------------------------------------------------------------
# Executor labels: 300
# --------------------------------------------------------------------------
def build_executor():
    owner_actions = [
        "Проверь сервер", "Отправь документы", "Подготовь отчёт", "Купи молоко",
        "Оплати интернет", "Забери посылку", "Позвони преподавателю",
        "Напиши коллеге", "Пришли файл", "Подпиши акт",
    ]
    owner_times = ["", " завтра", " вечером", " в пятницу", " через час"]
    owner_commit = [
        ("отправлю", "отчёт"), ("подготовлю", "договор"), ("проверю", "сервер"),
        ("оплачу", "интернет"), ("позвоню", "преподавателю"), ("заберу", "посылку"),
    ]
    joint_templates = [
        "Давай завтра созвонимся", "Давай завтра созвонимся в 18:00",
        "Встретимся в пятницу в 18:00", "Давай закажем билеты на субботу",
        "Нам нужно подготовить презентацию до среды",
        "Мы договорились вместе проверить смету завтра",
    ]
    third_templates = [
        "Он должен отправить документы", "Она должна проверить сервер",
        "Они должны подготовить отчёт", "Ему нужно оплатить счёт",
        "Ей необходимо передать документы завтра", "Им надо закончить отчёт вечером",
        "Петя должен забрать заказ", "Вася обязан подписать договор",
    ]
    unknown_templates = [
        "Завтра нужно отправить презентацию", "В пятницу надо подготовить отчёт",
        "Завтра необходимо проверить сервер", "Вечером нужно оплатить интернет",
        "До пятницы нужно подписать договор", "Через час надо позвонить врачу",
    ]
    owner_reminders = [
        ("проверить", "сервер"), ("оплатить", "счёт"), ("отправить", "документы"),
        ("подготовить", "отчёт"), ("позвонить", "врачу"), ("забрать", "заказ"),
        ("подписать", "акт"), ("сделать", "презентацию"), ("купить", "молоко"),
        ("проверить", "смету"),
    ]
    rows = []
    executors = ["OWNER", "COUNTERPART", "JOINT", "THIRD_PARTY", "UNKNOWN"]
    for i in range(300):
        executor = executors[i % 5]
        variant = i // 5
        if executor == "OWNER":
            if variant % 4 == 0:
                verb, obj = owner_commit[variant % len(owner_commit)]
                role, text = "owner", f"Я завтра {verb} {obj}"
            elif variant % 4 == 1:
                inf, obj = owner_reminders[variant % len(owner_reminders)]
                role, text = "peer", f"Напомни мне завтра {inf} {obj}"
            elif variant % 4 == 2:
                role, text = "peer", f"Завтра {owner_actions[variant % len(owner_actions)].lower()}"
            else:
                role, text = "peer", owner_actions[variant % len(owner_actions)] + " завтра"
        elif executor == "COUNTERPART":
            if variant % 2 == 0:
                verb, obj = owner_commit[variant % len(owner_commit)]
                role, text = "peer", f"Я завтра {verb} {obj}"
            else:
                role, text = "owner", f"Завтра {owner_actions[variant % len(owner_actions)].lower()}"
        elif executor == "JOINT":
            role, text = "peer", joint_templates[variant % len(joint_templates)]
            if variant >= len(joint_templates):
                text = f"Слушай, {text[:1].lower() + text[1:]}"
        elif executor == "THIRD_PARTY":
            role, text = ("peer", third_templates[variant % len(third_templates)])
            if variant >= len(third_templates):
                text = f"Кстати, {text[:1].lower() + text[1:]}"
        else:
            role, text = "peer", unknown_templates[variant % len(unknown_templates)]
            if variant >= len(unknown_templates):
                text = f"Короче, {text[:1].lower() + text[1:]}"
        rows.append({
            "id": f"EXE-{i+1:04d}", "split": split_for(i // 25), "group": f"executor:{executor}:{variant%6}",
            "role": role, "text": text, "expected_executor": executor,
        })
    return rows


# --------------------------------------------------------------------------
# Temporal labels: 300
# --------------------------------------------------------------------------
def build_temporal():
    zone = "Europe/Moscow"
    from zoneinfo import ZoneInfo
    tz = ZoneInfo(zone)
    base = datetime(2026, 12, 1, 10, 0, 0, tzinfo=tz)  # Tuesday
    stamp = int(base.timestamp())
    templates = [
        ("завтра", "day", "TOMORROW_09", "TOMORROW_21"),
        ("послезавтра", "day", "DAY2_09", "DAY2_21"),
        ("сегодня", "unknown", None, None),
        ("в понедельник", "day", "NEXT_MON_09", "NEXT_MON_21"),
        ("во вторник", "unknown", None, None),
        ("в среду", "day", "TOMORROW_09", "TOMORROW_21"),
        ("в четверг", "day", "THU_09", "THU_21"),
        ("в пятницу", "day", "FRI_09", "FRI_21"),
        ("в субботу", "day", "SAT_09", "SAT_21"),
        ("в воскресенье", "day", "SUN_09", "SUN_21"),
        ("через минуту", "exact", "+60", None),
        ("через пять минут", "exact", "+300", None),
        ("через десять минут", "exact", "+600", None),
        ("через полчаса", "exact", "+1800", None),
        ("через час", "exact", "+3600", None),
        ("через два часа", "exact", "+7200", None),
        ("через неделю", "exact", "+604800", None),
        ("через пару часов", "approximate", "+7200", None),
        ("через пару дней", "approximate", "+172800", None),
        ("в течение часа", "approximate", "+3600", None),
        ("завтра в 15:00", "exact", "TOMORROW_15", None),
        ("завтра в 18:00", "exact", "TOMORROW_18", None),
        ("завтра в 09:30", "exact", "TOMORROW_0930", None),
        ("послезавтра в 17:00", "exact", "DAY2_17", None),
        ("в пятницу в 18:00", "exact", "FRI_18", None),
        ("в четверг в 12:00", "exact", "THU_12", None),
        ("к пяти вечера", "deadline", "TODAY_17", None),
        ("до 12:00", "deadline", "TODAY_12", None),
        ("сегодня после 18:00", "interval", "TODAY_18", "TODAY_23"),
        ("завтра с 14 до 16", "interval", "TOMORROW_14", "TOMORROW_16"),
        ("с 10:00 до 12:00", "interval", "TOMORROW_10", "TOMORROW_12"),
        ("между 14 и 16", "interval", "TODAY_14", "TODAY_16"),
        ("завтра утром", "approximate", "TOMORROW_09", "TOMORROW_12"),
        ("сегодня вечером", "approximate", "TODAY_18", "TODAY_21"),
        ("завтра после обеда", "approximate", "TOMORROW_14", "TOMORROW_17"),
        ("до конца месяца", "day", "MONTH_END_09", "MONTH_END_21"),
        ("до конца недели", "day", "SUNDAY_09", "SUNDAY_21"),
        ("на следующей неделе", "day", "NEXT_MON_09", "NEXT_SUN_21"),
        ("через несколько дней", "unknown", None, None),
        ("после работы", "unknown", None, None),
        ("после пар", "unknown", None, None),
        ("ближе к вечеру", "unknown", None, None),
        ("к выходным", "unknown", None, None),
        ("если успею, завтра", "conditional", None, None),
        ("до пятницы, если получится", "conditional", None, None),
        ("в пятницу к шести", "deadline", "FRI_18", None),
        ("через два дня после встречи", "unknown", None, None),
        ("завтра в 17:00", "exact", "TOMORROW_17", None),
    ]
    prefixes = ["", "Кстати, ", "Слушай, ", "Пожалуйста, ", "Ну, ", "Так, ", "Просто, ", "Интересно, "]
    rows = []
    for i in range(300):
        text, precision, due_key, end_key = templates[i % len(templates)]
        round_index = i // len(templates)
        prefix = prefixes[round_index % len(prefixes)]
        if prefix:
            text = prefix + (text[:1].lower() + text[1:])
        rows.append({
            "id": f"TMP-{i+1:04d}", "split": split_for(i // 20), "group": f"temporal:{i%len(templates)}",
            "stamp": stamp, "zone": zone, "text": text,
            "expected_precision": precision,
            "expected_due_key": due_key, "expected_end_key": end_key,
        })
    return rows


# --------------------------------------------------------------------------
# Multi-task: 200
# --------------------------------------------------------------------------
def build_multitask():
    actions = [
        ("Купи продукты", "купи продукты"),
        ("Отправь отчёт", "отправь отчёт"),
        ("Оплати интернет", "оплати интернет"),
        ("Проверь сервер", "проверь сервер"),
        ("Забери документы", "забери документы"),
        ("Позвони преподавателю", "позвони преподавателю"),
        ("Подготовь презентацию", "подготовь презентацию"),
        ("Сделай отчёт", "сделай отчёт"),
        ("Напиши коллеге", "напиши коллеге"),
        ("Подпиши акт", "подпиши акт"),
        ("Загрузи таблицу", "загрузи таблицу"),
        ("Исправь ошибку", "исправь ошибку"),
    ]
    safe_seps = ["; ", ", потом ", ". ", ", затем "]
    rows = []
    seen = set()
    for mod in ("none", "last", "first", "header"):
        for start in range(len(actions)):
            for count in (2, 3, 4):
                if mod == "header" and count != 3:
                    continue
                for sep_idx, sep in enumerate(safe_seps):
                    base_index = (start * 3 + count + sep_idx) % 12
                    if mod == "header":
                        chosen = [actions[(start + j) % len(actions)] for j in range(3)]
                        text = "До пятницы выполни все три задачи: " + ", ".join(a[0] for a in chosen)
                    else:
                        chosen = [actions[(start + j) % len(actions)] for j in range(count)]
                        pieces = [a[0] for a in chosen]
                        if mod == "last":
                            pieces[-1] = pieces[-1] + " завтра в 15:00"
                        elif mod == "first":
                            pieces[0] = pieces[0] + " завтра"
                        text = sep.join(pieces)
                    if text in seen:
                        continue
                    seen.add(text)
                    rows.append({
                        "id": f"MUL-{len(rows)+1:04d}",
                        "split": split_for(base_index % 4 + (start % 4)),
                        "group": f"multitask:{base_index}",
                        "role": "peer", "text": text,
                        "expected_actions": [a[1] for a in chosen],
                    })
                    if len(rows) >= 200:
                        return rows
    raise ValueError("cannot build 200 multitask rows")


# --------------------------------------------------------------------------
# Clarification scenarios: 200 (multi-turn context updates)
# --------------------------------------------------------------------------
def build_clarifications():
    base_tasks = [
        ("Отправь документы", "Документы", "отправить"), ("Проверь сервер", "Сервер", "проверить"),
        ("Подготовь презентацию", "Презентацию", "подготовить"), ("Купи продукты", "Продукты", "купить"),
        ("Оплати интернет", "Интернет", "оплатить"), ("Забери посылку", "Посылку", "забрать"),
        ("Позвони преподавателю", "Позвони", "позвонить"), ("Подпиши акт", "Акт", "подписать"),
        ("Сделай отчёт", "Отчёт", "сделать"), ("Проверь смету", "Смету", "проверить"),
    ]
    rows = []
    for i in range(200):
        task_text, _, _ = base_tasks[i % len(base_tasks)]
        kind = i % 10
        if kind == 0:
            messages = [
                {"sender": "peer", "text": task_text},
                {"sender": "peer", "text": "Только завтра в 15:00"},
            ]
            expected = {"count": 1, "status": "SCHEDULED", "due_hm": [15, 0], "day_offset": 1}
        elif kind == 1:
            messages = [
                {"sender": "peer", "text": task_text + " завтра в 10:00"},
                {"sender": "peer", "text": "Лучше в пятницу в 16:00"},
            ]
            expected = {"count": 1, "status": "SCHEDULED", "due_hm": [16, 0], "weekday": 4}
        elif kind == 2:
            messages = [
                {"sender": "peer", "text": task_text + " завтра в 12:00"},
                {"sender": "peer", "text": "Без срока"},
            ]
            expected = {"count": 1, "status": "PENDING", "due": None}
        elif kind == 3:
            messages = [
                {"sender": "peer", "text": task_text},
                {"sender": "peer", "text": "Отбой"},
            ]
            expected = {"count": 1, "status": "CANCELLED"}
        elif kind == 4:
            messages = [
                {"sender": "peer", "text": "Завтра в 18:00 нужно отправить презентацию"},
                {"sender": "owner", "text": "Я возьму на себя"},
            ]
            expected = {"count": 1, "status": "SCHEDULED", "assignee": "owner", "due_hm": [18, 0]}
        elif kind == 5:
            messages = [
                {"sender": "peer", "text": "Подпиши договор"},
                {"sender": "owner", "text": "Я уже подписал договор"},
            ]
            expected = {"count": 1, "status": "COMPLETED"}
        elif kind == 6:
            messages = [
                {"sender": "peer", "text": "Скинь документы по проекту"},
                {"sender": "voice", "text": "Только в PDF"},
            ]
            expected = {"count": 1, "body_contains": "PDF"}
        elif kind == 7:
            messages = [
                {"sender": "peer", "text": "Передай документы завтра в 15:00"},
                {"sender": "peer", "text": "Лучше в 18:00"},
            ]
            expected = {"count": 1, "status": "SCHEDULED", "due_hm": [18, 0], "day_offset": 1}
        elif kind == 8:
            messages = [
                {"sender": "peer", "text": "Завтра в 15:00 пришли отчёт"},
                {"sender": "peer", "text": "Без срока"},
                {"sender": "peer", "text": "Через два часа"},
            ]
            expected = {"count": 1, "status": "SCHEDULED", "relative_seconds": 7200}
        else:
            messages = [
                {"sender": "peer", "text": task_text},
                {"sender": "peer", "text": "Как дела?"},
                {"sender": "peer", "text": "Завтра в 15:00"},
            ]
            expected = {"count": 1, "status": "PENDING", "due": None}
        rows.append({
            "id": f"CLR-{i+1:04d}", "split": split_for(i // 15), "group": f"clarification:{kind}",
            "messages": messages, "expected": expected,
        })
    return rows


# --------------------------------------------------------------------------
# Anti-spam scenarios: 100
# --------------------------------------------------------------------------
def build_antispam():
    texts = [
        "Купи молоко", "Проверь сервер", "Отправь документы", "Подготовь отчёт",
        "Оплати интернет", "Позвони врачу", "Забери посылку", "Подпиши акт",
        "Сделай презентацию", "Загрузи таблицу",
    ]
    rows = []
    for i in range(100):
        kind = i % 10
        text = texts[i % len(texts)]
        if kind == 0:
            spec = {"kind": "replay_same_mid", "text": text, "replays": 3}
        elif kind == 1:
            spec = {"kind": "restart_replay", "text": text}
        elif kind == 2:
            spec = {"kind": "multi_action_replay", "text": "Купи молоко; проверь сервер; отправь отчёт"}
        elif kind == 3:
            spec = {"kind": "silent_candidate", "text": "Давай завтра созвонимся"}
        elif kind == 4:
            spec = {"kind": "overdue_once", "text": text + " через минуту"}
        elif kind == 5:
            spec = {"kind": "protected_ignored", "text": text}
        elif kind == 6:
            spec = {"kind": "uncertain_ignored", "text": "Может, завтра сделаю"}
        elif kind == 7:
            spec = {"kind": "group_key", "text": "Купи молоко; проверь сервер"}
        elif kind == 8:
            spec = {"kind": "duplicate_text_different_mid", "text": text}
        else:
            spec = {"kind": "voice_replay", "text": text}
        rows.append({
            "id": f"ASP-{i+1:04d}", "split": split_for(i // 12), "group": f"antispam:{kind}", **spec,
        })
    return rows


# --------------------------------------------------------------------------
# Cleanup scenarios: 50
# --------------------------------------------------------------------------
def build_cleanup():
    faulty = [
        "Дай ссылку", "выздоравливай брат", "отметь на истории", "давай",
        "го художник ии", "Брось все", "Езжай домой", "Дай наушники",
        "Секс и рок-н-ролл. Цалуй в носик", "пытаюсь попасть в поликлинику",
        "я займусь этим вопросом", "ща я ему напишу", "я открою историю",
        "Ну закинь что как делать", "Ты мне напиши сколько скинуть и куда",
        "Дай номер и на какой банк кидать", "но скажите скок скинуть",
        "Да конечно, щас всё брошу и побегу", "Убей меня этим отчётом",
        "Я завтра пришлю документы", "Я уже отправил отчёт", "Он должен отправить документ",
        "Может, завтра сделаю", "Если бы завтра сделали отчёт", "Я читаю книгу",
    ]
    valid = [
        "Купи молоко", "Проверь сервер", "Отправь документы", "Подготовь отчёт",
        "Оплати интернет", "Забери посылку", "Позвони преподавателю", "Подпиши акт",
        "Сделай презентацию", "Напомни мне завтра проверить сервер",
    ]
    rows = []
    for i in range(50):
        rows.append({
            "id": f"CLN-{i+1:04d}", "split": split_for(i // 6), "group": f"cleanup:{i%10}",
            "faulty_text": faulty[i % len(faulty)],
            "valid_text": valid[(i * 3) % len(valid)],
            "faulty_role": "peer",
        })
    return rows


# --------------------------------------------------------------------------
# Multi-message scenarios: 500
# --------------------------------------------------------------------------
def build_scenarios():
    tasks = [
        "Отправь документы", "Проверь сервер", "Подготовь презентацию", "Купи продукты",
        "Оплати интернет", "Забери посылку", "Позвони преподавателю", "Подпиши акт",
        "Сделай отчёт", "Проверь смету",
    ]
    rows = []
    for i in range(500):
        task = tasks[i % len(tasks)]
        kind = i % 10
        if kind == 0:
            messages = [("peer", task), ("peer", "Только завтра в 15:00")]
            expected = {"count": 1, "status": "SCHEDULED", "due_hm": [15, 0], "day_offset": 1}
        elif kind == 1:
            messages = [("peer", task), ("peer", "Отбой")]
            expected = {"count": 1, "status": "CANCELLED"}
        elif kind == 2:
            messages = [("peer", "Подпиши договор"), ("owner", "Я уже подписал договор")]
            expected = {"count": 1, "status": "COMPLETED"}
        elif kind == 3:
            messages = [("peer", "Завтра в 18:00 нужно отправить презентацию"), ("owner", "Я возьму на себя")]
            expected = {"count": 1, "status": "SCHEDULED", "assignee": "owner", "due_hm": [18, 0]}
        elif kind == 4:
            messages = [("peer", task + " завтра в 18:00"), ("peer", "Лучше в пятницу к трём")]
            expected = {"count": 1, "status": "SCHEDULED", "due_hm": [15, 0], "weekday": 4}
        elif kind == 5:
            messages = [("peer", task), ("peer", "Как дела?"), ("peer", "Завтра в 15:00")]
            expected = {"count": 1, "status": "PENDING", "due": None}
        elif kind == 6:
            messages = [("peer", "Я завтра отправлю документы"), ("owner", "Хорошо")]
            expected = {"count": 0}
        elif kind == 7:
            messages = [("owner", "Я завтра отправлю отчёт"), ("peer", "Спасибо")]
            expected = {"count": 1, "status": "SCHEDULED", "assignee": "owner"}
        elif kind == 8:
            messages = [("peer", "Скинь документы по проекту"), ("peer", "Только в PDF")]
            expected = {"count": 1, "body_contains": "PDF"}
        else:
            messages = [("peer", task + " завтра в 10:00"), ("peer", "Без срока")]
            expected = {"count": 1, "status": "PENDING", "due": None}
        rows.append({
            "id": f"SCN-{i+1:04d}", "split": split_for(i // 50), "group": f"scenario:{kind}",
            "messages": [{"sender": s, "text": t} for s, t in messages],
            "expected": expected,
        })
    return rows


# --------------------------------------------------------------------------
# Voice scenarios: 200
# --------------------------------------------------------------------------
def build_voice():
    verb_obj = [
        ("Купи", "молоко"), ("Проверь", "сервер"), ("Отправь", "документы"),
        ("Подготовь", "отчёт"), ("Оплати", "интернет"), ("Забери", "посылку"),
        ("Позвони", "врачу"), ("Подпиши", "акт"), ("Сделай", "презентацию"),
        ("Загрузи", "таблицу"),
    ]
    times = [
        " завтра", " через час", " завтра в 15:00", " к пятнице", " после обеда",
        " сегодня вечером", " через два часа", " в понедельник", " завтра утром", " до пятницы",
    ]
    prefixes = ["", "Пожалуйста, ", "Слушай, ", "Ну, "]
    positives = []
    for vi, (verb, obj) in enumerate(verb_obj):
        for ti, when in enumerate(times):
            positives.append(f"{prefixes[(vi + ti) % len(prefixes)]}{verb} {obj}{when}")
    positives += [
        f"Напомни мне завтра {inf} {obj}"
        for inf, obj in [
            ("проверить", "сервер"), ("оплатить", "счёт"), ("купить", "молоко"),
            ("отправить", "документы"), ("позвонить", "врачу"), ("забрать", "заказ"),
            ("подготовить", "отчёт"), ("написать", "коллеге"), ("подписать", "акт"),
            ("сделать", "презентацию"),
        ]
    ]
    negatives = [
        "Привет", "Доброе утро", "Добрый день", "Спокойной ночи", "Хорошего дня",
        "Спасибо", "Как дела?", "Ты молодец", "До связи", "Люблю тебя",
        "Дай ссылку", "Дай наушники", "Передай соль", "Погаси свет", "Открой окно",
        "Принеси воды", "выздоравливай брат", "Езжай домой", "Отметь на истории", "Брось все",
        "Может, завтра сделаю", "Наверное, позвоню", "Хз, подумаю потом", "Если бы завтра сделали отчёт",
        "Я читаю книгу", "Сегодня отличная погода", "Мы уже едем", "Я люблю мороженое",
        "Он должен отправить документы", "Я завтра пришлю документы", "Не надо завтра звонить",
        "Сколько скинуть?", "Куда идём?", "Ты где?", "Что делаешь?", "Где встречаемся?",
        "Убей меня этим отчётом", "Да конечно, щас всё брошу и побегу", "Представь себе", "Скажи честно",
    ]
    neg_prefix = ["", "Ну, ", "Слушай, ", "Кстати, "]
    neg_suffix = ["", " 🙂", "!", "."]
    negatives = [
        (neg_prefix[i % len(neg_prefix)] + base if not base.endswith(("?", "!")) else base)
        + (neg_suffix[(i // len(negatives)) % len(neg_suffix)] if not base.endswith(("?", "!")) else "")
        for i, base in enumerate(negatives)
    ]
    rows = []
    for i in range(200):
        positive = i < 100
        if positive:
            text = positives[i % len(positives)]
            role = "peer"
        else:
            text = negatives[(i - 100) % len(negatives)]
            role = "peer" if i % 4 == 0 else "owner"
            if "пришлю документы" in text:
                role = "peer"
        rows.append({
            "id": f"VOI-{i+1:04d}", "split": split_for(i // 20), "group": f"voice:{i%10}",
            "role": role, "text": text, "expected_task": positive,
        })
    return rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=OUT)
    args = parser.parse_args()
    out = args.output
    out.mkdir(parents=True, exist_ok=True)
    builders = {
        "labeled.jsonl": build_labeled,
        "contrast.jsonl": build_contrast,
        "executor.jsonl": build_executor,
        "temporal.jsonl": build_temporal,
        "multitask.jsonl": build_multitask,
        "clarifications.jsonl": build_clarifications,
        "antispam.jsonl": build_antispam,
        "cleanup.jsonl": build_cleanup,
        "scenarios.jsonl": build_scenarios,
        "voice.jsonl": build_voice,
    }
    manifest = {
        "format": 1,
        "version": "2.5.6",
        "synthetic_only": True,
        "splits": list(SPLITS),
        "files": {},
    }
    for name, builder in builders.items():
        rows = builder()
        write_jsonl(out / name, rows)
        data = (out / name).read_bytes()
        manifest["files"][name] = {
            "rows": len(rows),
            "sha256": hashlib.sha256(data).hexdigest(),
        }
    (out / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
