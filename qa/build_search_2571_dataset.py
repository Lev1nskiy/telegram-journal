"""Deterministic synthetic Deep Search 2.5.7.1 dataset (dev/calibration/holdout).

All archive messages and queries are generated from synthetic templates and
word pools. No real Telegram accounts, messages, contacts or external data are
used. The three splits contain disjoint archive facts.  The frozen SHA-256 of
each split is written to manifest.json; the final holdout must not be used for
feature/threshold tuning.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
DEFAULT = ROOT / "qa" / "search_2571"

FEMALE_NAMES = ["Анна", "Мария", "Ольга", "Елена", "Наташа", "Ирина", "Света", "Юля",
                "Таня", "Ксения"]
MALE_NAMES = ["Пётр", "Иван", "Сергей", "Дмитрий", "Алексей", "Павел", "Михаил", "Андрей",
              "Николай", "Артём"]
FEMALE_SURNAMES = ["Смирнова", "Иванова", "Кузнецова", "Лебедева", "Новикова", "Волкова",
                   "Павлова", "Соловьёва", "Никитина", "Михайлова"]
MALE_SURNAMES = ["Петров", "Соколов", "Попов", "Козлов", "Морозов", "Зайцев", "Орлов",
                 "Васильев", "Фёдоров", "Белов"]
FEMALE_PATRONYMICS = ["Ивановна", "Петровна", "Сергеевна", "Алексеевна", "Дмитриевна",
                      "Михайловна", "Андреевна", "Павловна", "Николаевна", "Викторовна"]
MALE_PATRONYMICS = ["Иванович", "Петрович", "Сергеевич", "Алексеевич", "Дмитриевич",
                    "Михайлович", "Андреевич", "Павлович", "Николаевич", "Викторович"]
COMPANIES = ["«Ромашка»", "«Вектор»", "«СтройГрад»", "«ТехноПарк»", "«МедСервис»",
             "«АвтоДом»", "«Логистик Плюс»", "«Финанс Групп»", "«СофтЛайн»",
             "«Мебель Сити»", "«ТурБюро»", "«ПищеПром»", "«ЭнергоСеть»",
             "«СвязьИнвест»", "«СтройМонтаж»", "«АгроМир»", "«МедиаХолл»",
             "«Консалт»", "«Прогресс»", "«Гарант»"]
SERVICES = ["интернет", "коммунальные услуги", "мобильная связь", "хостинг сервера",
            "страховка машины", "штрафы ГИБДД", "квартплата", "домофон", "телефон",
            "кабельное телевидение", "парковка", "детский садик", "кружки сына",
            "интернет в офисе", "сервер", "домен сайта", "пропуск на работу",
            "спортзал", "подписка на музыку", "доставка воды"]
CLINICS = ["МедСервис", "Здоровье", "Альфа", "Сириус", "Вита", "Пульс", "Клиника 24",
           "Доктор Плюс", "Нева", "Орион", "Гарант", "Профиль", "Звезда", "Надежда",
           "Восход", "Салют", "Атлант", "Меридиан", "Вега", "Кама"]
DOCTORS = ["стоматолог", "терапевт", "окулист", "невролог", "хирург", "кардиолог",
           "педиатр", "дерматолог", "лор-врач", "уролог", "гинеколог", "эндокринолог",
           "аллерголог", "массажист", "психолог", "ортопед", "пульмонолог",
           "нефролог", "гастроэнтеролог", "иммунолог"]
PLACES = ["северный вокзал", "южный вокзал", "кафе на Тверской", "парк Сокольники",
          "главный вход", "библиотека", "кофейня на Арбате", "станция метро",
          "торговый центр", "сквер у театра", "аэропорт", "набережная",
          "речной порт", "гостиница", "университет", "клиника", "спортзал",
          "офис на Ленина", "ресторан у площади", "коворкинг"]
TOPICS = ["ремонт кухни", "переезд офиса", "отпуск в Сочи", "свадьба", "день рождения",
          "новый проект", "покупка машины", "учёба", "ипотека", "релиз",
          "конференция", "перевод", "квартирный вопрос", "страховка", "здоровье",
          "отпускные даты", "дизайн", "переговоры", "бюджет", "закупка оборудования"]
CITIES = ["Москва", "Санкт-Петербург", "Казань", "Екатеринбург", "Новосибирск", "Омск",
          "Самара", "Ростов-на-Дону", "Уфа", "Краснодар", "Сочи", "Тюмень", "Иркутск",
          "Владивосток", "Хабаровск", "Пермь", "Воронеж", "Саратов", "Томск", "Ярославль"]
HOTELS = ["Альфа", "Бета", "Гамма", "Вега", "Сириус", "Орион", "Меридиан", "Атлант",
          "Турист", "Космос", "Звезда", "Восход", "Прибой", "Бриз", "Салют",
          "Русь", "Москва", "Нева", "Урал", "Кама"]
DAYS = ["в понедельник", "во вторник", "в среду", "в четверг", "в пятницу", "в субботу",
        "в воскресенье", "завтра", "послезавтра", "через неделю", "в следующую среду",
        "в следующий вторник", "в пятницу вечером", "в субботу утром", "в воскресенье днём",
        "в понедельник утром", "во вторник вечером", "в четверг после обеда",
        "в среду после работы", "в субботу после обеда"]
OTHER_DAYS = [d for d in DAYS if d not in ("завтра", "послезавтра", "через неделю")]
TIMES = ["в девять утра", "в десять утра", "в одиннадцать", "в полдень", "в час дня",
         "в два часа", "в три часа", "в четыре часа", "в пять вечера", "в шесть вечера",
         "в семь вечера", "в восемь вечера", "в девять вечера", "в десять вечера",
         "в половине десятого", "в четверть восьмого", "без пятнадцати шесть",
         "в 09:30", "в 14:15", "в 18:40"]
AMOUNTS = ["540", "1200", "2500", "3100", "4300", "780", "920", "1450", "2100", "6300",
           "990", "1750", "2890", "3400", "4100", "5600", "720", "860", "1980", "4750"]
DEVICES = ["холодильник", "стиральная машина", "посудомойка", "духовка", "котёл",
           "телевизор", "компьютер", "пылесос", "микроволновка", "водонагреватель",
           "кондиционер", "роутер", "принтер", "плита", "вытяжка", "варочная панель",
           "морозилка", "насос", "обогреватель", "зарядное устройство"]
ROOMS = ["на кухне", "в ванной", "в спальне", "в гостиной", "в коридоре", "на балконе",
         "в офисе", "на складе", "в подвале", "на чердаке", "в гараже", "в кладовке",
         "в прихожей", "в кабинете", "в детской", "в прачечной", "в мастерской",
         "в серверной", "в столовой", "в подсобке"]
OCCASIONS = ["завтрака", "ужина", "пикника", "праздничного стола", "дня рождения", "гостей",
             "поездки", "отдыха", "дачи", "семейного обеда", "праздника", "отпуска",
             "пикника в парке", "встречи друзей", "ужина с родителями", "субботнего обеда",
             "воскресного завтрака", "детского праздника", "новоселья", "вечеринки"]
PRODUCTS = ["молоко", "хлеб", "яйца", "сыр", "кефир", "масло", "курицу", "рыбу", "овощи",
            "фрукты", "кофе", "чай", "сахар", "соль", "макароны", "рис", "печенье", "сок",
            "йогурт", "корм для кота"]
ABSENT = [
    "аренда яхты", "покупка вертолёта", "ремонт бассейна", "доставка пианино",
    "страховка снегохода", "билеты на балет", "отель на Мальдивах", "кредит на дачу",
    "покупка мотоцикла", "ремонт камина", "установка солнечных панелей", "заказ фуршета",
    "поездка в Исландию", "курс дайвинга", "покупка квадрокоптера", "доставка рояля",
    "страховка яхты", "билеты на оперу", "аренда коттеджа в горах", "покупка скутера",
    "ремонт вертолётной площадки", "установка бассейна", "заказ кейтеринга",
    "поездка в Антарктиду", "курс верховой езды", "покупка гидроцикла", "доставка скульптуры",
    "страховка вертолёта", "билеты на фестиваль в Тбилиси", "аренда замка",
    "покупка самоката", "ремонт маяка", "установка фонтана", "заказ шоколадного фонтана",
    "поездка на Камчатку", "курс парусного спорта", "покупка парашюта", "доставка витража",
    "страховка квадроцикла", "билеты на карнавал в Рио", "аренда виллы", "покупка телескопа",
    "ремонт часовой башни", "установка камина", "заказ торта с фейерверком",
    "поездка в Патагонию", "курс сомелье", "покупка дирижабля", "доставка мозаики",
    "страховка гидроцикла", "билеты на чемпионат по крикету", "аренда маяка",
    "покупка подводной лодки", "ремонт акведука", "установка телескопа",
    "заказ оперного певца", "поездка в Тибет", "курс икебаны", "покупка воздушного шара",
    "доставка гобелена", "страховка воздушного шара", "билеты на фестиваль льда",
]
ABSENT_PERSONS = ["бухгалтер Виктория", "курьер Аркадий", "дизайнер Кристина",
                  "архитектор Роман", "юрист Вероника", "повар Геннадий", "садовник Эдуард",
                  "фотограф Милана", "переводчик Олег", "врач Валерия"]
NEG_PREFIX = "Оплату"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from journal_nlp import morphology


def inflect(phrase: str, case: str) -> str:
    """Inflect a short noun/adjective phrase; keep immutable tokens as-is."""
    if morphology is None:
        return phrase
    from journal_nlp import warmup
    result = []
    for token in phrase.split():
        clean = re.sub(r"[^а-яёa-z]", "", token, flags=re.I)
        if not clean or clean.lower() != token.lower():
            result.append(token)
            continue
        chosen = None
        try:
            for item in warmup().parse(clean)[:8]:
                if item.tag.POS in ("NOUN", "ADJF", "PRTF", "NPRO"):
                    inflected = item.inflect({case})
                    if inflected is not None:
                        chosen = inflected.word
                        break
        except Exception:
            chosen = None
        if chosen and token[:1].isupper():
            chosen = chosen[:1].upper() + chosen[1:]
        result.append(chosen or token)
    return " ".join(result)


def wrong_day(day, key):
    """A different day phrase whose normalized tokens do not overlap with day."""
    day_tokens = set(re.findall(r"[а-яёa-z]+", day.casefold().replace("ё", "е")))
    candidates = [value for value in OTHER_DAYS
                  if not (day_tokens & set(re.findall(r"[а-яёa-z]+", value.casefold().replace("ё", "е"))))]
    if not candidates:
        candidates = [value for value in DAYS if value != day]
    return candidates[key % len(candidates)]


def pair_at(k, left, right):
    a = left[k % len(left)]
    b = right[(7 * k + k // len(left)) % len(right)]
    return a, b


def typo_word(text: str) -> str:
    words = list(re.finditer(r"[А-Яа-яЁёA-Za-z]{5,}", text))
    if not words:
        return text
    match = max(words, key=lambda m: (len(m.group(0)), -m.start()))
    word = match.group(0)
    for index in range(1, len(word) - 1):
        if word[index].lower() != word[index + 1].lower():
            broken = word[:index] + word[index + 1] + word[index] + word[index + 2:]
            return text[:match.start()] + broken + text[match.end():]
    return text


def names(k):
    """Gender-consistent unique full name for a non-negative index."""
    value = k % 2000
    half = value // 2
    first = half % 10
    surname = (half // 10) % 10
    patronymic = (half // 100) % 10
    if value % 2 == 0:
        return FEMALE_NAMES[first], f"{FEMALE_SURNAMES[surname]} {FEMALE_PATRONYMICS[patronymic]}"
    return MALE_NAMES[first], f"{MALE_SURNAMES[surname]} {MALE_PATRONYMICS[patronymic]}"


def pick(pool, k):
    return pool[(3 * k + k // len(pool)) % len(pool)]


def meeting_fact(k, stamp):
    first, last = names(k)
    person = f"{first} {last}"
    topic = pick(TOPICS, k)
    place = pick(PLACES, k)
    day = pick(DAYS, k)
    time = pick(TIMES, k)
    message = (f"Встреча с участником «{person}» по теме «{topic}» назначена {day} {time}, "
               f"место — {place}.")
    f = dict(person=person, person_ins=person, topic=topic, topic_gen=inflect(topic, "gent"),
             place=place, day=day, time=time, stamp=stamp)
    q = {
        "exact": [
            "Где встреча с участником «{person}» по теме «{topic}»?",
            "Какое место у встречи с участником «{person}» по теме «{topic}»?",
        ],
        "morphological": [
            "Во сколько встреча с участником «{person}» по поводу «{topic_gen}»?",
            "Когда мы увидимся с участником «{person}» по вопросу «{topic_gen}»?",
        ],
        "typo": [
            "Где встреча с участником «{person}» по теме «{typo_topic}»?",
            "Во сколько встреча с участником «{typo_person}» по теме «{topic}»?",
        ],
        "paraphrase": [
            "Напомни, во сколько мы увидимся с участником «{person}» по вопросу «{topic}»?",
            "Какое место выбрали для встречи с участником «{person}», тема «{topic}»?",
        ],
        "context": [
            "Напомни, пожалуйста, где назначалась встреча с участником «{person}» по теме «{topic}»?",
            "Подскажи, во сколько встреча с участником «{person}», которую обсуждали по теме «{topic}»?",
        ],
        "dates_numbers_entities": [
            "На какой день назначена встреча с участником «{person}» по теме «{topic}»?",
            "Во сколько {day} встреча с участником «{person}» по теме «{topic}»?",
        ],
    }
    return message, f, q, dict(typo_topic=typo_word(topic), typo_person=typo_word(person))


def payment_fact(k, stamp, negated=False):
    service, company = pair_at(k, SERVICES, COMPANIES)
    service_gen = service
    person_first, person_last = names(k + 100)
    person = f"{person_first} {person_last}"
    day = pick(DAYS, k)
    amount = pick(AMOUNTS, k)
    if negated:
        message = (f"Оплату услуги «{service}» для {company} {day} я не проводил: "
                   f"сумма {amount} рублей, чек не отправлял.")
        f = dict(service=service, service_gen=service_gen, company=company, person=person,
                 day=day, amount=amount, stamp=stamp)
        q = {
            "negation": [
                "Я не оплачивал услугу «{service}» для {company} {day}?",
                "Оплату услуги «{service}» для {company} {day} я не проводил?",
                "Что я не оплатил {day}: услугу «{service}» для {company}?",
            ]
        }
        return message, f, q, {}
    message = (f"Оплата услуги «{service}» для {company} прошла {day}, сумма {amount} рублей; "
               f"чек отправил сотрудник «{person}».")
    f = dict(service=service, service_gen=service_gen, company=company,
             person=person, day=day, amount=amount, stamp=stamp)
    q = {
        "exact": [
            "Сколько составила оплата услуги «{service}» для {company}?",
            "Кому отправили чек об оплате услуги «{service}» для {company}?",
        ],
        "morphological": [
            "Какая сумма оплаты услуги «{service}» для {company}?",
            "Когда прошла оплата услуги «{service}» для {company}?",
        ],
        "typo": [
            "Сколько стоила оплата услуги «{typo_service}» для {company}?",
            "Кому отправили чек об оплате услуги «{service}» для {typo_company}?",
        ],
        "paraphrase": [
            "Во сколько обошлась услуга «{service}» для {company} {day}?",
            "Какую сумму мы перевели за услугу «{service}» в пользу {company}?",
        ],
        "context": [
            "Напомни, пожалуйста, сколько мы заплатили за услугу «{service}» для {company}?",
            "Подскажи, какая сумма прошла по оплате услуги «{service}» для {company}?",
        ],
        "dates_numbers_entities": [
            "Сколько рублей мы заплатили {day} за услугу «{service}» для {company}?",
            "Какая сумма чека за услугу «{service}» от {company}?",
        ],
    }
    return message, f, q, dict(typo_service=typo_word(service), typo_company=typo_word(company))


def parcel_fact(k, stamp):
    company = pick(COMPANIES, k + 3)
    point = pick(PLACES, k + 5)
    day = pick(DAYS, k + 2)
    time = pick(TIMES, k + 4)
    code = f"TR-{1000 + ((k * 137) % 9000):04d}"
    message = (f"Посылка {code} от {company} прибыла в {point} {day} {time}; "
               f"забрать можно в течение трёх дней.")
    f = dict(code=code, company=company, point=point, day=day, time=time, stamp=stamp)
    q = {
        "exact": [
            "Где получить посылку {code} от {company}?",
            "Куда прибыла посылка {code} от {company}?",
        ],
        "morphological": [
            "В какой пункт прибыла посылка {code} от {company} {day}?",
            "Когда прибыла посылка {code} от {company}?",
        ],
        "typo": [
            "Где получить посылку {code} от {typo_company}?",
            "Куда прибыла посылка {code} от {typo_company}?",
        ],
        "paraphrase": [
            "Во сколько можно забрать заказ {code} в {point}?",
            "Где теперь находится моя посылка {code} от {company}?",
        ],
        "context": [
            "Напомни, пожалуйста, куда пришла моя посылка {code} от {company}?",
            "Подскажи, когда можно получить посылку {code} от {company} в {point}?",
        ],
        "dates_numbers_entities": [
            "Когда посылка {code} от {company} будет в {point}?",
            "Во сколько {day} посылка {code} от {company} прибывает в {point}?",
        ],
    }
    return message, f, q, dict(typo_company=typo_word(company), typo_code=typo_word(code))


def appointment_fact(k, stamp):
    doctor, clinic = pair_at(k, DOCTORS, CLINICS)
    doctor_gen = "лор-врача" if doctor == "лор-врач" else inflect(doctor, "gent")
    doctor_dat = "лор-врачу" if doctor == "лор-врач" else inflect(doctor, "datv")
    day = pick(DAYS, k + 6)
    time = pick(TIMES, k + 8)
    code = f"T-{2000 + ((k * 149) % 7000):04d}"
    room = f"{1 + (k * 3) % 40}"
    message = (f"Талон {code}: приём у {doctor_gen} в клинике «{clinic}» {day} {time}, "
               f"кабинет {room}.")
    f = dict(doctor=doctor, doctor_gen=doctor_gen, clinic=clinic, code=code, room=room,
             day=day, time=time, stamp=stamp)
    q = {
        "exact": [
            "Когда приём у {doctor_gen} в клинике «{clinic}»?",
            "Какой талон на приём у {doctor_gen} в клинике «{clinic}»?",
        ],
        "morphological": [
            "На какое время назначен приём {doctor} в клинике «{clinic}»?",
            "В каком кабинете приём у {doctor_gen} в клинике «{clinic}»?",
        ],
        "typo": [
            "Когда приём у {typo_doctor_gen} в клинике «{clinic}»?",
            "Какой талон на приём у {doctor_gen} в клинике «{typo_clinic}»?",
        ],
        "paraphrase": [
            "Во сколько назначен визит к {doctor_dat} в клинику «{clinic}»?",
            "Во сколько мне идти к {doctor_dat} в клинику «{clinic}»?",
        ],
        "context": [
            "Напомни, пожалуйста, когда у меня приём у {doctor_gen} в клинике «{clinic}»?",
            "Подскажи, какой кабинет у {doctor_gen} в клинике «{clinic}»?",
        ],
        "dates_numbers_entities": [
            "На какой день и время назначен приём у {doctor_gen} в клинике «{clinic}»?",
            "В какое время {day} приём у {doctor_gen} в клинике «{clinic}»?",
        ],
    }
    return message, f, q, dict(typo_doctor_gen=typo_word(doctor_gen), typo_clinic=typo_word(clinic),
                                doctor_dat=doctor_dat)


def home_fact(k, stamp):
    master_first, master_last = names(k + 200)
    master = f"{master_first} {master_last}"
    device = pick(DEVICES, k + 1)
    room = pick(ROOMS, k + 2)
    day = pick(DAYS, k + 3)
    time = pick(TIMES, k + 5)
    amount = pick(AMOUNTS, k + 4)
    code = f"HM-{3000 + ((k * 151) % 6000):04d}"
    message = (f"Мастер «{master}» починит {device} {room} {day} {time}; "
               f"вызов стоит {amount} рублей, заявка {code}.")
    f = dict(master=master, device=device, room=room, day=day, time=time, amount=amount,
             code=code, stamp=stamp)
    q = {
        "exact": [
            "Когда мастер «{master}» починит {device} {room}?",
            "Сколько стоит вызов мастера «{master}» для {device}?",
        ],
        "morphological": [
            "В какое время мастер «{master}» отремонтирует {device} ({room})?",
            "Какая заявка у мастера «{master}» на ремонт {device_gen}?",
        ],
        "typo": [
            "Когда мастер «{typo_master}» починит {device} {room}?",
            "Сколько стоит вызов мастера «{master}» для {typo_device}?",
        ],
        "paraphrase": [
            "Во сколько придёт специалист «{master}» починить {device} {room}?",
            "Какую сумму заплатим за ремонт {device_gen} мастером «{master}»?",
        ],
        "context": [
            "Напомни, пожалуйста, когда мастер «{master}» починит {device} {room}?",
            "Подскажи, сколько будет стоить ремонт {device_gen} у мастера «{master}»?",
        ],
        "dates_numbers_entities": [
            "На какой день назначен ремонт {device_gen} мастером «{master}»?",
            "Сколько рублей стоит вызов мастера «{master}» {day}?",
        ],
    }
    return message, f, q, dict(typo_master=typo_word(master), typo_device=typo_word(device),
                                device_gen=inflect(device, "gent"))


def vacation_fact(k, stamp):
    city, hotel = pair_at(k, CITIES, HOTELS)
    day = pick(DAYS, k + 7)
    day2 = pick(DAYS, k + 11)
    time = pick(TIMES, k + 9)
    code = f"VC-{4000 + ((k * 163) % 5000):04d}"
    message = (f"Отпуск в городе {city}, отель «{hotel}», бронь {code}: заезд {day} {time}, "
               f"выезд {day2}.")
    f = dict(city=city, hotel=hotel, code=code, day=day, day2=day2, time=time, stamp=stamp)
    q = {
        "exact": [
            "Когда заезд в отель «{hotel}» в городе {city}?",
            "Какая бронь у отеля «{hotel}» в городе {city}?",
        ],
        "morphological": [
            "В какой город мы едем в отпуск в отель «{hotel}»?",
            "На какой день назначен заезд в отель «{hotel}» в городе {city}?",
        ],
        "typo": [
            "Когда заезд в отель «{typo_hotel}» в городе {city}?",
            "Какая бронь у отеля «{hotel}» в городе {typo_city}?",
        ],
        "paraphrase": [
            "Во сколько мы заселимся в гостиницу «{hotel}» в городе {city}?",
            "Когда начинается отдых в городе {city}, гостиница «{hotel}»?",
        ],
        "context": [
            "Напомни, пожалуйста, когда заезд в отель «{hotel}» в городе {city}?",
            "Подскажи, во сколько заселение в гостиницу «{hotel}» в городе {city}?",
        ],
        "dates_numbers_entities": [
            "На какой день и время заезд в отель «{hotel}» в городе {city}?",
            "Когда выезд из отеля «{hotel}» в городе {city}?",
        ],
    }
    return message, f, q, dict(typo_hotel=typo_word(hotel), typo_city=typo_word(city))


SCENARIOS = {
    "meeting": meeting_fact,
    "payment": payment_fact,
    "parcel": parcel_fact,
    "appointment": appointment_fact,
    "home": home_fact,
    "vacation": vacation_fact,
}

SPLIT_SPEC = {
    "dev": {
        "answerable": {"exact": 75, "morphological": 65, "typo": 65,
                       "paraphrase": 95, "context": 65, "dates_numbers_entities": 60,
                       "negation": 35, "ambiguous": 30},
        "negative": 110, "normal_facts": 100, "neg_facts": 12, "amb_pairs": 10,
        "offset": 0, "neg_offset": 0, "amb_offset": 0,
    },
    "calibration": {
        "answerable": {"exact": 75, "morphological": 60, "typo": 60,
                       "paraphrase": 90, "context": 60, "dates_numbers_entities": 70,
                       "negation": 35, "ambiguous": 30},
        "negative": 120, "normal_facts": 100, "neg_facts": 12, "amb_pairs": 10,
        "offset": 40, "neg_offset": 30, "amb_offset": 30,
    },
    "holdout": {
        "answerable": {"exact": 110, "morphological": 95, "typo": 95,
                       "paraphrase": 135, "context": 95, "dates_numbers_entities": 40,
                       "negation": 50, "ambiguous": 60},
        "negative": 320, "normal_facts": 120, "neg_facts": 17, "amb_pairs": 20,
        "offset": 80, "neg_offset": 60, "amb_offset": 60,
    },
}


def build_split(name):
    spec = SPLIT_SPEC[name]
    base = 1_800_000_000
    messages = []
    queries = []
    facts = []
    per_scenario = [spec["normal_facts"] // 6 + (1 if i < spec["normal_facts"] % 6 else 0)
                    for i in range(6)]
    scenario_names = list(SCENARIOS)
    local = {key: 0 for key in scenario_names}
    mid = 0
    query_no = 0
    # Build normal answerable facts first.
    for sidx, scenario in enumerate(scenario_names):
        for j in range(per_scenario[sidx]):
            k = spec["offset"] + j
            mid += 1
            message, fields, templates, helpers = SCENARIOS[scenario](k, base + mid * 10)
            messages.append({"id": mid, "text": message, "theme": scenario, "split": name})
            facts.append(dict(id=mid, scenario=scenario, fields=fields, templates=templates,
                              helpers=helpers, local=local[scenario]))
            local[scenario] += 1
    # Build negated payment facts (answerable negation only).
    neg_facts = []
    for j in range(spec["neg_facts"]):
        k = 120 + spec["neg_offset"] + j
        mid += 1
        message, fields, templates, helpers = payment_fact(k, base + mid * 10, negated=True)
        messages.append({"id": mid, "text": message, "theme": "neg_payment", "split": name})
        item = dict(id=mid, scenario="neg_payment", fields=fields, templates=templates,
                    helpers=helpers, local=j)
        neg_facts.append(item)
    # Build ambiguous pairs: two messages share a topic and both are relevant.
    amb_pairs = []
    for j in range(spec["amb_pairs"]):
        k = spec["amb_offset"] + j
        topic_base, department = pair_at(k, TOPICS, COMPANIES)
        topic = f"{topic_base} — {department.strip('«»')}"
        day = pick(DAYS, k + 12)
        person_first, person_last = names(k + 300)
        person = f"{person_first} {person_last}"
        choice_a = f"вариант № {100 + (k * 17) % 800}"
        choice_b = f"вариант № {200 + (k * 29) % 700}"
        ids = []
        for choice in (choice_a, choice_b):
            mid += 1
            ids.append(mid)
            message = (f"На встрече {day} обсудили тему «{topic}» и выбрали {choice}; "
                       f"ответственный — {person}.")
            messages.append({"id": mid, "text": message, "theme": "decision", "split": name})
        amb_pairs.append(dict(ids=ids, topic=topic, day=day, person=person,
                              choices=[choice_a, choice_b], local=j))

    qid = 0

    def add_query(text, category, gold, theme, answerable=True, explicit_id=None):
        nonlocal qid
        qid += 1
        item = dict(id=explicit_id or f"Q-{name[:1].upper()}-{qid:05d}", text=text,
                    gold=list(gold), category=category, theme=theme,
                    answerable=answerable)
        queries.append(item)

    # Normal answerable query categories: cycle facts, two template slots each.
    normal_categories = ("exact", "morphological", "typo", "paraphrase", "context",
                         "dates_numbers_entities")
    for category in normal_categories:
        need = spec["answerable"][category]
        produced = 0
        offset = 0
        while produced < need and offset < 20:
            progressed = False
            for fact in facts:
                if produced >= need:
                    break
                templates = fact["templates"].get(category, [])
                if not templates:
                    continue
                slot = (fact["local"] + offset) % len(templates)
                # Balance template choice without skipping facts that lack support.
                if offset > 0 and fact["local"] % 2 != 0 and offset == 1:
                    continue
                context = {**fact["fields"], **fact["helpers"]}
                try:
                    text = templates[slot].format(**context)
                except KeyError:
                    continue
                if any(q["text"] == text for q in queries):
                    continue
                add_query(text, category, [fact["id"]], fact["scenario"])
                produced += 1
                progressed = True
            if not progressed and offset > 1:
                break
            offset += 1
        if produced != need:
            raise SystemExit(f"{name}: category {category} produced {produced}/{need}")

    # Negation answerable queries: 3 templates per negated fact.
    need = spec["answerable"]["negation"]
    produced = 0
    for slot in range(3):
        for fact in neg_facts:
            if produced >= need:
                break
            text = fact["templates"]["negation"][slot].format(**fact["fields"])
            if any(q["text"] == text for q in queries):
                continue
            add_query(text, "negation", [fact["id"]], "neg_payment")
            produced += 1
    if produced != need:
        raise SystemExit(f"{name}: negation produced {produced}/{need}")

    # Ambiguous queries: 3 templates per pair, both messages relevant.
    need = spec["answerable"]["ambiguous"]
    produced = 0
    amb_templates = (
        "Что решили по теме «{topic}»?",
        "Какие варианты выбрали по теме «{topic}»?",
        "Какое решение приняли по теме «{topic}»?",
    )
    for slot in range(3):
        for pair in amb_pairs:
            if produced >= need:
                break
            text = amb_templates[slot].format(**pair)
            if any(q["text"] == text for q in queries):
                continue
            add_query(text, "ambiguous", pair["ids"], "decision")
            produced += 1
    if produced != need:
        raise SystemExit(f"{name}: ambiguous produced {produced}/{need}")

    # Hard no-answer queries.  They deliberately share theme words/entities with
    # the archive but lack the matching anchor, carry the wrong date/number or
    # contradict negation.
    negative_queries = []
    absent_quota = {"dev": 50, "calibration": 50, "holdout": 80}[name]
    fact_trap_limit = spec["negative"] - absent_quota

    def add_negative(text, kind):
        if text in negative_queries or any(q["text"] == text for q in queries):
            return False
        if kind != "absent_fact" and len(negative_queries) >= fact_trap_limit:
            return False
        negative_queries.append(text)
        add_query(text, "negative", [], "negative", answerable=False)
        queries[-1]["negative_kind"] = kind
        return True

    meeting_facts = [f for f in facts if f["scenario"] == "meeting"]
    payment_facts = [f for f in facts if f["scenario"] == "payment"]
    parcel_facts = [f for f in facts if f["scenario"] == "parcel"]
    appointment_facts = [f for f in facts if f["scenario"] == "appointment"]
    home_facts = [f for f in facts if f["scenario"] == "home"]
    vacation_facts = [f for f in facts if f["scenario"] == "vacation"]
    for idx, fact in enumerate(meeting_facts):
        f = fact["fields"]
        other = pick(TOPICS, 100 + idx + spec["offset"])
        if other == f["topic"]:
            other = TOPICS[(TOPICS.index(other) + 1) % len(TOPICS)]
        add_negative(f"Когда встреча с участником «{f['person']}» по теме «{other}»?", "wrong_entity_pair")
        add_negative(f"Во сколько встреча с участником «{f['person']}» {wrong_day(f['day'], idx + spec['offset'])}?",
                     "missing_anchor")
    for idx, fact in enumerate(payment_facts):
        f = fact["fields"]
        add_negative(f"Я не оплачивал услугу «{f['service']}» для {f['company']} {f['day']}?", "polarity")
        bad_day = wrong_day(f["day"], idx + 5 + spec["offset"])
        add_negative(f"Сколько мы заплатили {bad_day} за услугу «{f['service']}» для {f['company']}?",
                     "date_conflict")
    for idx, fact in enumerate(parcel_facts):
        f = fact["fields"]
        wrong_code = f"TR-{9000 + ((idx * 211 + spec['offset']) % 999):04d}"
        add_negative(f"Где получить посылку {wrong_code} от {f['company']}?", "code_conflict")
        add_negative(f"Когда посылка {f['code']} от {f['company']} прибудет в обсерваторию?", "missing_anchor")
    for idx, fact in enumerate(appointment_facts):
        f = fact["fields"]
        other_clinic = CLINICS[(CLINICS.index(f["clinic"]) + 7 + idx) % len(CLINICS)]
        if other_clinic == f["clinic"]:
            other_clinic = CLINICS[(CLINICS.index(other_clinic) + 1) % len(CLINICS)]
        add_negative(f"Когда приём у {f['doctor_gen']} в клинике «{other_clinic}»?", "wrong_entity_pair")
        add_negative(f"Какой талон на приём у {f['doctor_gen']} {wrong_day(f['day'], idx + 9)}?",
                     "missing_anchor")
    for idx, fact in enumerate(home_facts):
        f = fact["fields"]
        wrong_master = names(400 + idx + spec["offset"] + 50)[0] + " " + names(400 + idx + spec["offset"] + 50)[1]
        add_negative(f"Когда мастер «{wrong_master}» починит {f['device']} {f['room']}?", "wrong_entity_pair")
        add_negative(f"Сколько стоит вызов мастера «{f['master']}» для другого устройства {pick(DEVICES, idx + 11)}?",
                     "missing_anchor")
    for idx, fact in enumerate(vacation_facts):
        f = fact["fields"]
        other_city = CITIES[(CITIES.index(f["city"]) + 5 + idx) % len(CITIES)]
        if other_city == f["city"]:
            other_city = CITIES[(CITIES.index(other_city) + 1) % len(CITIES)]
        add_negative(f"Когда заезд в отель «{f['hotel']}» в городе {other_city}?", "wrong_entity_pair")
        add_negative(f"Какая бронь у отеля «{f['hotel']}» в обсерватории?", "missing_anchor")
    # Negated facts: a positive statement is not answered by a negated message.
    for idx, fact in enumerate(neg_facts):
        f = fact["fields"]
        add_negative(f"Я оплатил услугу «{f['service']}» для {f['company']} {f['day']}?", "polarity")
        other = pick(SERVICES, 50 + idx + spec["offset"])
        if other == f["service"]:
            other = SERVICES[(SERVICES.index(other) + 1) % len(SERVICES)]
        add_negative(f"Сколько стоит услуга «{other}» для {f['company']}?", "missing_anchor")
    # Absent-fact grammatical hard negatives with many unique subjects.
    absent_templates = (
        "Сколько стоило оформить: {subject}?",
        "Когда мы обсуждали {subject}?",
        "Где найти договор по теме: {subject}?",
        "Кто отвечает за {subject}?",
        "На какую дату запланировано: {subject}?",
        "Где получить документы по проекту: {subject}?",
        "Какие сроки у задачи: {subject}?",
        "Сколько стоит доставка для: {subject}?",
        "Куда отправить заявку на: {subject}?",
        "Когда состоится встреча по вопросу: {subject}?",
    )
    cursor = 0
    offset_subject = {"dev": 0, "calibration": 20, "holdout": 40}[name]
    while len(negative_queries) < spec["negative"]:
        subject = ABSENT[(offset_subject + cursor * 3) % len(ABSENT)]
        template = absent_templates[(cursor + offset_subject) % len(absent_templates)]
        text = template.format(subject=subject)
        add_negative(text, "absent_fact")
        cursor += 1
        if cursor > 5000:
            raise SystemExit(f"{name}: could not generate enough unique negative queries")
    # Ensure no negative query accidentally has an exact lexical match to a message.
    # This is checked by the quality harness too; here only basic counts/uniqueness.
    if len(messages) != spec["normal_facts"] + spec["neg_facts"] + 2 * spec["amb_pairs"]:
        raise SystemExit(f"{name}: unexpected message count {len(messages)}")
    qtexts = [q["text"] for q in queries]
    if len(qtexts) != len(set(qtexts)):
        dupes = [t for t in set(qtexts) if qtexts.count(t) > 1]
        raise SystemExit(f"{name}: duplicate queries {dupes[:3]}")
    if len({m["text"] for m in messages}) != len(messages):
        raise SystemExit(f"{name}: duplicate messages")
    answerable = [q for q in queries if q["answerable"]]
    if len(answerable) != sum(spec["answerable"].values()):
        raise SystemExit(f"{name}: answerable count mismatch {len(answerable)}")
    if len(queries) != len(answerable) + spec["negative"]:
        from collections import Counter
        raise SystemExit(f"{name}: total count mismatch {len(queries)} {Counter(q['category'] for q in queries)} {len(answerable)} {len(queries)-len(answerable)}")
    corpus = {
        "format": 1, "version": "2.5.7.1 RC", "split": name,
        "synthetic_only": True, "messages": messages, "queries": queries,
        "counts": {
            "messages": len(messages),
            "queries": len(queries),
            "answerable": len(answerable),
            "negative": len(queries) - len(answerable),
            "categories": {cat: sum(q["category"] == cat for q in queries)
                           for cat in sorted({q["category"] for q in queries})},
        },
    }
    return corpus


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT)
    args = parser.parse_args(argv)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    manifest = {"format": 1, "version": "2.5.7.1 RC", "synthetic_only": True, "splits": {}}
    for name in ("dev", "calibration", "holdout"):
        corpus = build_split(name)
        path = args.output_dir / f"{name}.json"
        raw = (json.dumps(corpus, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        path.write_bytes(raw)
        manifest["splits"][name] = {
            "file": path.name, "sha256": hashlib.sha256(raw).hexdigest(),
            "counts": corpus["counts"],
        }
    manifest_path = args.output_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                             encoding="utf-8", newline="\n")
    print(json.dumps({"manifest": str(manifest_path), "splits": {
        key: {"sha256": value["sha256"], "counts": value["counts"]}
        for key, value in manifest["splits"].items()}}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
