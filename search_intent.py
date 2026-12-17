"""Conversational query understanding for Deep Search 2.0 (2.5.7 RC).

Strips question words and conversational helper verbs from a query before
morphological/fuzzy content matching, so natural phrases such as
«Когда мы договорились встретиться у вокзала?» find the message that contains
the concrete place/entity even when the literal question words are absent.
Keeps the strict exact path and never relaxes access filters.
"""

from __future__ import annotations

from functools import lru_cache
import re

from archive_search import normalize
from search_matching import forms, rank, tokens
from rapidfuzz.distance import DamerauLevenshtein

STOPWORDS = frozenset({
    "когда", "где", "куда", "откуда", "кто", "что", "чего", "какой", "какая",
    "какое", "какие", "каком", "какую", "сколько", "скок", "почему", "зачем",
    "как", "разве", "неужели", "ли", "мы", "я", "ты", "вы", "он", "она", "они",
    "мне", "нам", "тебе", "вам", "его", "ее", "её", "их", "нас", "вас", "мой",
    "моя", "мои", "наш", "наша", "наши", "ваш", "ваша", "ваши", "этот", "эта",
    "это", "эти", "тот", "та", "то", "те", "и", "в", "во", "на", "за", "к", "ко",
    "по", "под", "над", "о", "об", "от", "до", "из", "с", "со", "у", "для", "без",
    "при", "через", "между", "перед", "после", "около", "ради", "про", "не", "ни",
    "но", "а", "или", "да", "же", "бы", "уже", "ещё", "еще", "вот", "только",
    "просто", "очень", "можно", "нужно", "надо", "был", "была", "было", "были",
    "будет", "будут", "есть", "быть", "стать", "говорил", "говорила", "говорили",
    "сказал", "сказала", "сказали", "написал", "написала", "написали",
    "обещал", "обещала", "обещали", "пообещал", "пообещала", "пообещали",
    "договорились", "договаривались", "договориться", "условились",
    "встретимся", "встречаемся", "встретиться", "встреча", "встречи",
    "увидимся", "увидеться", "увидимся", "поговорить", "позвонить", "позвонил",
    "напомни", "напомнить", "просили", "просил", "просила", "попросил",
    "попросила", "скажи", "подскажи", "найди", "покажи", "поищи", "помоги",
    "насчет", "насчёт", "по", "поводу", "касается", "живем", "живём", "живет",
    "живёт", "жить", "ехать", "едем", "поехать", "идти", "идём", "идем",
    "ходить", "забрать", "забери", "получить", "получи", "купить", "купи",
    "купили", "взять", "возьми", "стоит", "стоимость", "стоят", "начинается",
    "начинаются", "отправляется", "отправляются", "проходит", "проходят",
    "будет", "будут", "надо", "нужно", "проверю", "проверить", "проверять",
    "оплатил", "оплатила", "оплатили", "заплатил", "заплатила", "заплатили",
    "приняли", "выбрали", "решили", "решение", "утвердили", "обсудили",
    "про", "под", "тем", "как", "время", "который", "которая", "которое",
    "которые", "нашего", "нашей", "нашем", "нашу", "этого", "этой", "этом",
    "эту", "того", "той", "том", "ту", "все", "всё", "всех", "всем", "всего",
    "сам", "сама", "сами", "само", "там", "тут", "здесь", "сейчас", "потом",
    "уже", "еще", "ещё", "также", "тоже", "только", "именно", "даже", "ведь",
    "вдруг", "опять", "снова", "около", "примерно", "около", "почти",
    "домашний", "домашнего", "домашнем", "домашнюю", "мой", "моего", "моей",
    "моем", "мою", "свой", "своего", "своей", "своем", "свою",
})

# Content words that are too generic in one theme should still be allowed as
# secondary evidence but cannot alone prove answer existence for a no-answer
# query; the scorer uses all remaining terms and coverage.
_MIN_TERM_LEN = 2


@lru_cache(maxsize=2048)
def _content_term(word):
    low = normalize(word)
    if not low or low in STOPWORDS or len(low) < _MIN_TERM_LEN:
        return None
    return low


def content_terms(query):
    """Ordered unique non-stopword terms from a conversational query."""
    normalized = normalize(query or "")
    result = []
    for word in tokens(normalized):
        term = _content_term(word)
        if term and term not in result:
            result.append(term)
    if not result:
        # Keep a fallback for very short/stopword-only exact queries.
        result = list(dict.fromkeys(tokens(normalized)))[:16]
    return result[:16]


def _term_match(term, words, lemmas):
    term_forms = forms(term)
    if term in words or term_forms & lemmas:
        return 0
    # Exact prefix of a long derived form ("страхов" vs "страховка") is
    # accepted only when both words are reasonably long.
    for word in words:
        if len(term) >= 5 and len(word) >= len(term) and word.startswith(term):
            return 1
        if len(word) >= 5 and len(term) >= len(word) and term.startswith(word):
            return 1
    if len(term) < 4:
        return None
    cutoff = 2 if len(term) >= 9 else 1
    # Allow one extra edit for long vowel-confusion typos while bounding ratio.
    if len(term) >= 7:
        cutoff = max(cutoff, 2)
    choices = [w for w in words if abs(len(w) - len(term)) <= cutoff]
    best = None
    for word in choices:
        distance = DamerauLevenshtein.distance(term, word, score_cutoff=cutoff)
        if distance > cutoff:
            continue
        if distance / max(1, len(term)) > (0.25 if len(term) <= 5 else 0.30 if len(term) <= 8 else 0.34):
            continue
        if best is None or distance < best:
            best = distance
    return best


def rank_query(query, raw, folded, mode="hybrid"):
    """Return a ranking tuple or None. Lower is better.

    Tier 0/1 are exact/phrase; tiers 2/3 are content/morphological/fuzzy after
    removing question words and helper verbs.  A candidate must match every
    content term, so unrelated messages are never admitted merely for sharing
    a question word.
    """
    direct = rank(query, raw, folded, mode=mode)
    if direct is not None:
        return direct
    if mode == "exact":
        return None
    terms = content_terms(query)
    if not terms:
        return None
    words = set(tokens(folded))
    lemmas = set().union(*(forms(w) for w in words)) if words else set()
    penalty = 0
    matched = 0
    for term in terms:
        value = _term_match(term, words, lemmas)
        if value is None:
            return None
        matched += 1
        penalty += value
    if not matched:
        return None
    # If every content term is a weak prefix/fuzzy hit use tier 3; exact/lemma
    # content gives tier 2 (still below literal full-phrase tier 1).
    return (2 if penalty == 0 else 3, penalty)
