"""Bounded colloquial Russian clocks shared by text, ASR, context and manual input."""
import re
from dataclasses import dataclass

ORDINALS = dict(zip(('первого','второго','третьего','четвертого','пятого','шестого',
                    'седьмого','восьмого','девятого','десятого','одиннадцатого','двенадцатого'), range(1,13)))
CARDINALS = dict(zip(('один','два','три','четыре','пять','шесть','семь','восемь',
                     'девять','десять','одиннадцать','двенадцать'), range(1,13)))
ORD = '|'.join(sorted(ORDINALS,key=len,reverse=True))
NUM = '|'.join(sorted(CARDINALS,key=len,reverse=True))
CLOCK = re.compile(r'\b(?:(?:пол\s*|половин[ауы]\s+)('+ORD+r')|четверть\s+('+ORD+r')|'
                   r'без\s+(десяти|пятнадцати|четверти|пяти|двадцати|\d{1,2})\s+('+NUM+r'|\d{1,2}))'
                   r'(?:\s+(утра|дня|вечера|ночи))?\b', re.I)
VAGUE = re.compile(r'\b(?:в начале (?:'+ORD+r')|к обеду|после обеда|под вечер|ближе к (?:вечеру|ночи)|к выходным)\b', re.I)
RELATIVE = re.compile(r'\bчерез\s+(полтора\s+часа|четверть\s+часа|пару\s+(?:часов|минут|дней))\b', re.I)


@dataclass(frozen=True)
class Rewrite:
    text: str
    expressions: tuple = ()
    reason: str = ''
    approximate: bool = False


def rewrite(text):
    """An explicit half-day is required: a date alone cannot select 01:30 vs 13:30."""
    conditional=re.search(r'\b(?:через\s+(?:\d+|[а-яё]+)\s+(?:минут\w*|час\w*|дн\w*|день|недел\w*)\s+после\b.{1,80}|(?:перед|после)\s+(?:выходом|выхода|встречей|встречи|совещанием|совещания|звонком|звонка))',text,re.I)
    if conditional:return Rewrite(text,(conditional[0],),'unknown')
    matches=list(CLOCK.finditer(text))
    if len(matches)>1:return Rewrite(text,tuple(m[0] for m in matches),'ambiguous')
    if matches:
        match=matches[0];half,quarter,amount,target,period=match.groups()
        if not period:
            periods=set(re.findall(r'\b(?:утра|дня|вечера|ночи)\b',text))
            period=next(iter(periods)) if len(periods)==1 else None
        if not period:return Rewrite(text,(match[0],),'unknown')
        if half or quarter:
            hour=(ORDINALS[half or quarter]-1)%12;minute=30 if half else 15
        else:
            value=int(target) if target.isdigit() else CARDINALS[target]
            minutes=int(amount) if amount.isdigit() else {'десяти':10,'пятнадцати':15,'четверти':15,'пяти':5,'двадцати':20}[amount]
            if not 1<=value<=12 or not 1<=minutes<=59:return Rewrite(text,(match[0],),'invalid')
            hour=(value-1)%12;minute=60-minutes
        if period in ('дня','вечера'):hour+=12
        before=text[:match.start()]
        # «после полтретьего» -> «после 14:30», а не «после в14:30».
        prefix='' if re.search(r'\b(?:в|к|до|после|перед|около|не раньше)\s+$',before,re.I) else 'в '
        return Rewrite(before+prefix+f'{hour:02d}:{minute:02d}'+text[match.end():],(match[0],))
    relative=RELATIVE.search(text)
    if relative:
        offset={'полтора часа':'90 минут','четверть часа':'15 минут','пару часов':'120 минут',
                'пару минут':'2 минуты','пару дней':'2 дня'}[relative[1]]
        return Rewrite(text[:relative.start()]+f'через {offset}'+text[relative.end():],(relative[0],),approximate='пару' in relative[1])
    colloquial_relative=re.search(
        r'\bчас(?:а|ов)?\s+через\s+(\d{1,3}|один|два|три|четыре|пять|шесть|семь|восемь|девять|десять|одиннадцать|двенадцать)\b',
        text,re.I)
    if colloquial_relative:
        number=colloquial_relative[1]
        return Rewrite(text[:colloquial_relative.start()]+f'через {number} часа'+text[colloquial_relative.end():],
                       (colloquial_relative[0],),approximate=True)
    morning=re.search(r'\bс\s+утра\b',text,re.I)
    if morning:
        return Rewrite(text[:morning.start()]+'утром'+text[morning.end():],(morning[0],))
    vague=VAGUE.search(text)
    if vague:return Rewrite(text,(vague[0],),'unknown')
    return Rewrite(text)


def remove_clock_spans(text):
    return RELATIVE.sub(' ',VAGUE.sub(' ',CLOCK.sub(' ',text)))
