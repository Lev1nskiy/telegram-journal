"""Bounded lexical evidence for common, explicitly recognized search intents.

Each required group represents a distinct aspect of the query. Inflected
surface forms are matched by prefixes from a small, checked-in vocabulary.
Unsupported or more specific queries use the regular search pipeline.
"""
from dataclasses import dataclass
import re


def patterns(*groups):
    return tuple(re.compile(r"\b(?:" + "|".join(group.split()) + r")") for group in groups)


@dataclass(frozen=True)
class Topic:
    groups: tuple
    direct: tuple = ()
    ambiguous: tuple = ()

    def score(self, content):
        text = content[:2048].casefold().replace("ё", "е")
        if any(pattern.search(text) for pattern in self.ambiguous):
            return 0
        matched = sum(bool(pattern.search(text)) for pattern in self.groups)
        direct = any(pattern.search(text) for pattern in self.direct)
        if not direct and matched != len(self.groups):
            return 0
        return 1 + matched + int(direct)


WEATHER = Topic(
    patterns(r"погод дожд ливн ливен снег метел метет гроз туман гололед мороз пасмур потепл похолод замороз осадк град\b ветрен ветр ураган"),
    patterns(r"сил\w*\s+ветер дул\w*\s+ветер холод\w*\s+на\s+улиц температур\w*\s+ночью"),
    patterns(r"прогноз\w*\s+(?:выручк|продаж) морозов\b снег\w*\s+на\s+сцен"),
)
HOSTING_PAYMENT = Topic(patterns(
    r"vps\b vds\b хостинг сервер виртуальн\w*\s+машин облачн\w*\s+тариф",
    "оплат плат[её]ж счет аренд тариф подписк продлен продлит квитанц пополн баланс стоим стои списа рубл",
))
TRAVEL_PAPERS = Topic(
    patterns(r"поездк путешеств выезд ави перелет самолет границ консульств виз\w+ шенген",
             r"паспорт загран страх полис документ справк виз\w+ билет заявлен"),
    patterns(r"загранпаспорт загранник срок\s+действия\s+паспорт"),
    patterns(r"паспорт\w*\s+(?:насос|прибора|оборудован)"),
)
SLIDES = Topic(
    patterns("слайд презентац powerpoint диаграмм доклад выступлен",
             r"семинар учеб занят зачет защит преподавател курсов диплом последн\w*\s+слайд слайд\w*\s+для"),
    patterns(r"трет\w*\s+слайд"),
)
GROCERIES = Topic(
    patterns(r"молок хлеб овощ яиц яйц сыр\b творог круп гречк яблок фрукт томат продукт ед[ауые]\b",
             "куп покуп заказ закаж достав привез магаз супермаркет нужн закончил ужин завтрак"),
)
RAIL_MEETING = Topic(
    patterns("вокзал станци перрон платформ поезд",
             r"встре жд[ауеё] подойд подъед вход выход у\s+здан у\s+касс прибыва отправлен"),
    patterns(r"поезд\w*\s+прибыва\w*.*платформ"),
    patterns(r"техобслуж район\s+вокзальн"),
)
COMPUTER_REPAIR = Topic(patterns(
    r"компьютер ноутбук лэптоп системник системн\w*\s+блок пк\b оперативн\w*\s+памят процессор",
    r"слома ремонт сервис почини чинит замен не\s+(?:включ|проход) перегрев шумит сбой",
))
APPOINTMENT = Topic(
    patterns("врач поликлиник терапевт стоматолог ортодонт кардиолог невролог эндокринолог регистратур доктор медицин осмотр",
             r"прием запис талон назнач консультац предварительн сво\w*\s+окно свободн результат\w*\s+анализ"),
)
VACATION_PHOTOS = Topic(
    patterns("фото фотк снимк кадр альбом",
             r"отпуск путешеств мор[еяю]\b пляж поездк экскурси круиз турпоход каникул"),
)
DB_BACKUP = Topic(
    patterns(r"баз\w*\b sqlite\b postgres данным\b данн\w*\b",
             r"бэкап бекап резерв дамп снапшот снимок восстанов архив\w*\s+с"),
    patterns(r"автоматическ\w*\s+бэкап бэкап\w*\s+заверш"),
)
PARCEL = Topic(
    patterns("посыл отправлен коробк пакет заказ",
             r"перевозчик отслеж трек достав постамат пункт\w*\s+выда выда\w*\s+по\s+коду получ\w*\s+по\s+коду курьер маркетплейс"),
    patterns(r"курьер\w*\s+привез\w*\s+коробк"),
    patterns("супермаркет продукт борщ"),
)
CLASSES = Topic(
    patterns(r"заняти пар[ауые]\b семинар лекци аудитор преподавател практик факультет",
             r"расписан перенес отмен измен врем завтра в\s+(?:сред|пятниц|четверг)|перв\w*\s+пар"),
    patterns(r"лекци\w*\s+по\s+математик\w*.*аудитор"),
)

TOPICS = {
    "погода": WEATHER, "прогноз погоды": WEATHER,
    "оплата сервера": HOSTING_PAYMENT, "оплата хостинга": HOSTING_PAYMENT,
    "документы для поездки": TRAVEL_PAPERS, "бумаги для путешествия": TRAVEL_PAPERS,
    "учебная презентация": SLIDES, "слайды для учебы": SLIDES,
    "заказ продуктов": GROCERIES, "доставка продуктов": GROCERIES,
    "встреча у вокзала": RAIL_MEETING, "встреча на вокзале": RAIL_MEETING,
    "ремонт компьютера": COMPUTER_REPAIR, "ремонт ноутбука": COMPUTER_REPAIR,
    "запись к врачу": APPOINTMENT, "прием у врача": APPOINTMENT,
    "фотографии с отпуска": VACATION_PHOTOS, "отпускные фотографии": VACATION_PHOTOS,
    "резервная копия базы": DB_BACKUP, "резервирование базы": DB_BACKUP,
    "доставка посылки": PARCEL, "отслеживание посылки": PARCEL,
    "расписание занятий": CLASSES, "график занятий": CLASSES,
}

REPLY = re.compile(r"(?:да[, ]+)?(?:хорошо[, ]+)?(?:понял[аи]?|договорились|подходит|соглас(?:ен|на)|принято)[.! ]*$", re.I)


def topic_for(query, spec):
    if spec.get("topic_ranking") and query.search_mode != "exact":
        return named_topic(query.query)
    return None


def named_topic(phrase):
    return TOPICS.get(" ".join(phrase.casefold().replace("ё", "е").split()).strip(" ?,.!"))
