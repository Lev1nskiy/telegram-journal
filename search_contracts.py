"""Контракты локального поиска и ограниченный разбор явных фильтров."""
from dataclasses import dataclass, field, asdict
from datetime import datetime, timedelta
import re
import shlex
from typing import Protocol
from zoneinfo import ZoneInfo


@dataclass
class SearchFilters:
    after: int | None = None
    before: int | None = None
    chat: int | None = None
    direction: str | None = None
    media: str | None = None
    links: bool = False
    edited: bool = False
    versions: str = 'all'
    transcript: bool = False
    attachment: str | None = None


@dataclass
class SearchQuery:
    owner: int
    query: str
    search_mode: str = 'hybrid'
    filters: SearchFilters = field(default_factory=SearchFilters)
    cursor: int = 0
    limit: int = 100
    requested_at: float = 0
    query_version: int = 1
    notices: list[str] = field(default_factory=list)


@dataclass
class SearchResult:
    source_id: int
    source_version: int
    source_type: str
    source_scope: str
    source_timestamp: int
    excerpt: str
    lexical_rank: int | None
    semantic_rank: int | None
    final_rank: float
    match_reason: str
    availability: str
    navigation_reference: int


class SearchProvider(Protocol):
    def search(self, query: SearchQuery) -> list[SearchResult]: ...


def parse_query(owner, value, *, now, zone='Europe/Moscow', filters=None, mode='hybrid'):
    """Не превращает произвольный текст в команды; неопределённые даты остаются текстом."""
    if len(value) > 400:
        raise ValueError('Запрос слишком длинный: до 200 символов без фильтров.')
    result = SearchQuery(owner, '', mode, SearchFilters(**(filters or {})), requested_at=now)
    words = shlex.split(value)
    if len(words) > 1 and re.fullmatch(r'[1-9][0-9]{0,15}', words[0]):
        result.filters.chat = int(words.pop(0))
    text = []
    index = 0
    media = {'text','photo','video','voice','video_note','document','audio','animation','sticker'}
    while index < len(words):
        word = words[index]
        if word in ('--exact','--semantic','--hybrid'):
            result.search_mode = word[2:]
        elif word in ('--incoming','--outgoing'):
            result.filters.direction = word[2:]
        elif word in ('--links','--edited','--transcript'):
            setattr(result.filters, word[2:], True)
        elif word in ('--from','--to','--chat','--type','--versions','--attachment'):
            index += 1
            if index == len(words):
                raise ValueError('Не указано значение фильтра '+word)
            arg = words[index]
            if word in ('--from','--to'):
                try:
                    date = datetime.strptime(arg, '%Y-%m-%d').replace(tzinfo=ZoneInfo(zone))
                except ValueError:
                    raise ValueError('Дата фильтра: ГГГГ-ММ-ДД.') from None
                if word == '--to':
                    date += timedelta(days=1)
                setattr(result.filters, 'after' if word=='--from' else 'before', int(date.timestamp()))
            elif word == '--chat' and re.fullmatch(r'[1-9][0-9]{0,15}', arg):
                result.filters.chat = int(arg)
            elif word == '--type' and arg in media:
                result.filters.media = arg
            elif word == '--versions' and arg in ('all','latest'):
                result.filters.versions = arg
            elif word == '--attachment' and arg in ('stored','unavailable'):
                result.filters.attachment = arg
            else:
                raise ValueError('Недопустимое значение фильтра '+word)
        elif word.startswith('--'):
            raise ValueError('Неизвестный фильтр '+word)
        else:
            text.append(word)
        index += 1
    phrase = ' '.join(text).strip()
    if result.search_mode != 'exact':
        current = datetime.fromtimestamp(now, ZoneInfo(zone))
        midnight = current.replace(hour=0,minute=0,second=0,microsecond=0)
        expressions = (
            (r'\b(?:за\s+)?сегодня\b', midnight, midnight+timedelta(days=1)),
            (r'\b(?:за\s+)?вчера\b', midnight-timedelta(days=1), midnight),
            (r'\bна прошлой неделе\b', midnight-timedelta(days=midnight.weekday()+7), midnight-timedelta(days=midnight.weekday())),
        )
        for pattern, start, end in expressions:
            if re.search(pattern, phrase, re.I) and result.filters.after is None and result.filters.before is None:
                result.filters.after, result.filters.before = int(start.timestamp()), int(end.timestamp())
                phrase = re.sub(pattern, '', phrase, flags=re.I).strip()
        recent = re.search(r'\bза последние (три|два|семь|\d{1,3}) (?:дня|дней|день)\b', phrase, re.I)
        if recent and result.filters.after is None and result.filters.before is None:
            count = {'три':3,'два':2,'семь':7}.get(recent[1].lower()) or int(recent[1])
            if 1 <= count <= 365:
                result.filters.after, result.filters.before = int((current-timedelta(days=count)).timestamp()), int(current.timestamp())
                phrase = phrase[:recent.start()]+phrase[recent.end():]
        if re.search(r'\bв начале месяца\b', phrase, re.I):
            result.notices.append('«В начале месяца» неоднозначно; уточните период в фильтрах.')
        months = ('январь','февраль','март','апрель','май','июнь','июль','август','сентябрь','октябрь','ноябрь','декабрь')
        month_expression = re.search(r'\bза\s+('+'|'.join(months)+r')(?:\s+(20\d{2}))?\b',phrase,re.I)
        if month_expression and result.filters.after is None and result.filters.before is None:
            month = months.index(month_expression[1].lower())+1
            year = int(month_expression[2]) if month_expression[2] else current.year-int(month>current.month)
            start = midnight.replace(year=year,month=month,day=1)
            finish = (start.replace(day=28)+timedelta(days=4)).replace(day=1)
            result.filters.after,result.filters.before=int(start.timestamp()),int(finish.timestamp())
            phrase=phrase[:month_expression.start()]+phrase[month_expression.end():]
        hints = ((r'^\s*(?:в каком\s+)?голосовом\b','voice'), (r'^\s*документы\b','document'),
                 (r'^\s*(?:фото|фотографии)\b','photo'), (r'^\s*видео\b','video'))
        from search_topics import named_topic
        phrase = re.sub(r'^(?:найди|покажи|поищи)\s+', '', phrase, flags=re.I)
        for pattern, kind in hints:
            if kind in ('document','photo') and named_topic(phrase) is not None:
                continue  # A named topic can be discussed in a plain text message.
            if result.filters.media is None and re.search(pattern, phrase, re.I):
                result.filters.media = kind
                phrase = re.sub(pattern, '', phrase, flags=re.I)
        if re.search(r'\bссылк[ауи]\b',phrase,re.I):
            result.filters.links = True
        phrase = re.sub(r'\s+', ' ', phrase).strip(' ?,.')
    if not 1 <= len(phrase) <= 200:
        raise ValueError('Введите поисковую фразу от 1 до 200 символов.')
    if result.filters.after is not None and result.filters.before is not None and result.filters.after >= result.filters.before:
        raise ValueError('Начало периода должно предшествовать концу.')
    result.query = phrase
    return result


def query_dict(query):
    return asdict(query)
