"""Pragmatic exclusions, not a profanity ban. No message content is logged."""
import re

DISMISSIVE_DIRECTION = re.compile(r'\b(?:на\s*х[уy]й|нах[уy]й|нафиг|нахрен|к\s+черту|в\s+жопу|в\s+задницу)\b', re.I)
DISMISSIVE_VERBS = {'идти','пойти','сходить','катиться','катать','валить','проваливать','отправляться','ехать','убираться','шагать','гулять'}
EMOTION_PREFIX = re.compile(r'^\s*(?:бля(?:ть|дь)?|заебал(?:ся|ась|ись)|задолбал(?:ся|ась|ись)|устал(?:а)?|пиздец|ебать|сука)(?:\s+уже)?\s*[,!—:-]\s*',re.I)


def semantic_text(text):
    # A detached emotional preface is not the predicate of the independent commitment.
    text=EMOTION_PREFIX.sub('',text,count=1)
    return re.sub(r'^\s*(?:слушай|послушай|слышь|слышишь|смотри)\s*[,!—:]\s*','',text,count=1,flags=re.I)


def exclusion(text):
    from journal_nlp import normalize,morphology
    t=normalize(text);words=re.findall(r'[а-яa-z]+',t)
    lemmas={p[0][0] for w in words if (p:=morphology(w))}
    if DISMISSIVE_DIRECTION.search(t) and (lemmas & DISMISSIVE_VERBS or re.search(r'\bпошл[оиа]\b',t)):
        return 'IDIOMATIC_DISMISSAL'
    if re.fullmatch(r'(?:ну\s+)?(?:ты|вы)\s+да(?:ешь|ете)[!.? ]*',t):
        return 'EMOTIONAL_IDIOM'
    if lemmas & {'отстать','отвязаться','отвалить'} and len(words)<=4:
        return 'SOCIAL_DISMISSAL'
    if re.fullmatch(r'(?:да\s+)?хоть\s+(?:завтра|сегодня|когда угодно)[!.? ]*',t):
        return 'UNCONFIRMED_AGREEMENT'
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
    return None
