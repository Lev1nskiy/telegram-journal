"""Pragmatic exclusions, not a profanity ban. No message content is logged."""
import re

DISMISSIVE_DIRECTION = re.compile(r'\b(?:на\s*х[уy]й|нах[уy]й|нафиг|нахрен|к\s+черту|в\s+жопу|в\s+задницу)\b', re.I)
DISMISSIVE_VERBS = {'идти','пойти','сходить','катиться','катать','валить','проваливать','отправляться','ехать','убираться','шагать','гулять'}
EMOTION_PREFIX = re.compile(r'^\s*(?:бля(?:ть|дь)?|заебал(?:ся|ась|ись)|задолбал(?:ся|ась|ись)|устал(?:а)?|пиздец|ебать|сука)(?:\s+уже)?\s*[,!—:-]\s*',re.I)


_REASSURANCE_TAIL = re.compile(r'\bне\s+(?:переживай|волнуйся|беспокойся|торопись|спеши)(?:те)?\b[!. ]*$', re.I)
_REASSURANCE_SEPARATORS = frozenset(',;—–-')


def semantic_text(text):
    # Reassurance addressed to the other person is not a negation of the
    # speaker's own action ("я завтра отправлю, не переживай").  Find the
    # anchored tail first and trim the preceding separator manually: a regex
    # like (?:\s*[,;-]\s*|\s+)\bне...$ backtracks quadratically on long
    # whitespace-only prefixes.
    tail = _REASSURANCE_TAIL.search(text)
    if tail:
        start = tail.start()
        while start > 0 and (text[start - 1].isspace() or text[start - 1] in _REASSURANCE_SEPARATORS):
            start -= 1
        if start < tail.start():
            text = text[:start]
    # A detached emotional or discourse preface is not the predicate.
    text=EMOTION_PREFIX.sub('',text,count=1)
    text=re.sub(r'^\s*(?:слушай|послушай|слышь|слышишь|смотри)\s*[,!—:]\s*','',text,count=1,flags=re.I)
    # Optional conversational particles before a clause («Ну, ...», «Ой, ...»).
    return re.sub(r'^\s*(?:ну|ой|эх|эй|кстати|короче|так|значит|просто)\b(?:\s*[,!—:]\s*|\s+)','',text,count=1,flags=re.I)


def exclusion(text):
    from journal_nlp import normalize,morphology
    t=normalize(semantic_text(text));t=re.sub(r'^пожалуйста[,\s]+','',t);words=re.findall(r'[а-яa-z]+',t)
    lemmas={p[0][0] for w in words if (p:=morphology(w))}
    if not re.search(r'\b(?:напомни|напомните|не забудь|не забудьте|я прошу|я поручаю)\b',t):
        # Предикат + метафорический объект. Дополнительный физический объект
        # снимает идиоматическое чтение: «мозги для макета», «голову робота».
        predicates={'купить':{'мозг'},'включить':{'голова'},'искать':{'дурак','совесть'},
            'поискать':{'дурак','совесть'},'раскатать':{'губа'},'закатать':{'губа'},
            'морочить':{'голова'},'пудрить':{'мозг'},'нести':{'чушь'},'вешать':{'лапша'},
            'прикусить':{'язык'},'смешить':{'тапочка','тапочек'},'провалиться':{'земля'}}
        nouns={p[0][0] for w in words if (p:=morphology(w)) and p[0][1]=='NOUN'}
        for predicate,objects in predicates.items():
            if predicate in lemmas and nouns and nouns<=objects:return 'METAPHORICAL_DISMISSAL'
        # Рамка переносного значения: предикат + аргументы. Любой внешний
        # предмет/источник снимает автоматический veto: пар ИЗ КОТЛА,
        # глаза МАНЕКЕНА, хвост СОБАКИ, очки ДЛЯ СЪЁМКИ.
        frames={
            'выпустить':{'пар'},'выпускать':{'пар'},
            'разуть':{'глаз'},'разувать':{'глаз'},
            'искать':{'ветер','поле'},'поискать':{'ветер','поле'},
            'засунуть':{'совет','мнение'},'засовывать':{'совет','мнение'},
        }
        for predicate,arguments in frames.items():
            if predicate in lemmas and nouns and nouns<=arguments:return 'FIGURATIVE_ARGUMENT_FRAME'
        # «пар» омонимичен родительному множественному «пара» у морфоанализатора.
        if lemmas&{'выпустить','выпускать'} and 'пар' in words and nouns<={'пар','пара'}:return 'FIGURATIVE_ARGUMENT_FRAME'
        if lemmas&{'снять','снимать'} and nouns=={'очки'} and 'розовый' in lemmas:return 'FIGURATIVE_ARGUMENT_FRAME'
        if 'держать' in lemmas and nouns=={'хвост','пистолет'}:return 'ENCOURAGEMENT_NOT_OBLIGATION'
        emotional_states={'спокойствие','самообладание','оптимизм','уверенность','терпение','надежда'}
        if lemmas&{'сохранить','сохранять','терять','потерять'} and nouns and nouns<=emotional_states:return 'EMOTIONAL_STATE_ADVICE'
        if lemmas&{'надеть','надевать','одеться','одеваться','кутаться','укутаться'} and not nouns and re.search(r'\b(?:теплее|потеплее|тепло|что-нибудь)\b',t):return 'CARE_WITHOUT_OBLIGATION'
        if 'убиться' in lemmas and nouns=={'стена'}:return 'HYPERBOLIC_DISMISSAL'
        if 'взять' in lemmas and nouns=={'рука'} and 'себя' in words:return 'EMOTIONAL_IDIOM'
        if 'уйти' in lemmas and 'глаз' in nouns and re.search(r'\bс глаз\w* (?:моих|моего)\b',t):return 'SOCIAL_DISMISSAL'
        if lemmas&{'идти','катиться'} and nouns and nouns<={'лес','колбаска','колбаса'}:return 'FIGURATIVE_DISMISSAL'
        # Забота описывает состояние адресата, а не передаваемый результат.
        self_care={'одеваться','одеться','утепляться','высыпаться','нервничать','грустить','мерзнуть','простудиться','унывать','проветриться'}
        if lemmas&self_care and not nouns and not re.search(r'\d{1,2}:\d{2}|\b(?:прошу|поручаю|до|к)\s',t):return 'CARE_WITHOUT_OBLIGATION'
        if 'гулять' in lemmas and not nouns and re.search(r'\b(?:больше|побольше)\b',t):return 'HEALTH_ADVICE'
        if 'пить' in lemmas and nouns<={'вода'} and re.search(r'\b(?:больше|побольше)\b',t):return 'HEALTH_ADVICE'
        if 'носить' in lemmas and nouns and nouns<={'шапка','шарф','куртка','пальто'} and not re.search(r'\d{1,2}:\d{2}',t):return 'CARE_WITHOUT_OBLIGATION'
        if re.search(r'^да[,]?\s+конечно[,]?\s+сейчас\b',t) and lemmas&{'мир','вселенная'}:return 'RHETORICAL_HYPERBOLE'
    if DISMISSIVE_DIRECTION.search(t) and (lemmas & DISMISSIVE_VERBS or re.search(r'\bпошл[оиа]\b',t)):
        return 'IDIOMATIC_DISMISSAL'
    if re.fullmatch(r'(?:ну\s+)?(?:ты|вы)\s+да(?:ешь|ете)[!.? ]*',t):
        return 'EMOTIONAL_IDIOM'
    if lemmas & {'отстать','отвязаться','отвалить'} and len(words)<=4:
        return 'SOCIAL_DISMISSAL'
    if re.fullmatch(r'(?:да\s+)?хоть\s+(?:завтра|сегодня|когда угодно)[!.? ]*',t):
        return 'UNCONFIRMED_AGREEMENT'
    if re.fullmatch(r'(?:ну\s+)?брось(?:те)?\s+(?:все|это|ерунду)[!. ]*',t):
        return 'DISMISSIVE_IDIOM'
    if re.search(r'\bубей(?:те)?\s+меня\b', t):
        return 'HYPERBOLIC_DISMISSAL'
    if re.search(r'\bда[,]?\s+конечно[,]?\s+(?:щас|сейчас)\b', t):
        return 'RHETORICAL_OR_SARCASTIC'
    if re.search(r'\b(?:может[,]?\s+(?:я\s+)?(?:завтра|позже|потом|сегодня)|авось|если получится|если успею|постараюсь(?:\s+как-нибудь)?)\b',t):
        return 'UNCERTAIN_COMMITMENT'
    # Hedging a first-person promise differs from a polite second-person request.
    # Segmentation runs first, so a separate imperative is still evaluated independently.
    if re.search(r'\bможет\b',t) and any(
        p[1]=='VERB' and p[3]=='1per' and p[5]=='futr'
        for w in words for p in morphology(w)[:4]
    ):
        return 'UNCERTAIN_COMMITMENT'
    if re.search(r'\b(?:ага[,]?\s+щас|разбежал(?:ся|ась)|держи карман|когда рак|после дождичка|в другой жизни)\b',t):
        return 'RHETORICAL_OR_SARCASTIC'
    if (re.search(r'\b(?:ага|да-да|конечно|ну\s+да)\b', t)
            and re.search(r'\b(?:жди|рассказывай|размечтал\w*|три\s+раза|два\s+раза|щас|сейчас)\b', t)
            and not re.search(r'\b(?:завтра|сегодня|послезавтра)\b|\d{1,2}:\d{2}', t)):
        return 'RHETORICAL_OR_SARCASTIC'
    from memory_intent_v2 import exclusion as semantic_construction_exclusion
    return semantic_construction_exclusion(text)
