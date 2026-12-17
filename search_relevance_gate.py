"""Adaptive query-aware relevance gate for local Deep Search (2.5.7.1).

Pure in-memory feature extraction and calibrated scoring.  No network, file,
logging or persistence access.  The gate never decides access: callers pass
only owner/scope/filter-checked candidates and apply a hard lexical/structured
veto before ranking.  It combines local E5 cosine with bounded lexical/anchor
evidence, date/number/code constraints, negation polarity and coverage; the
weight vector is calibrated on the development/calibration splits only.
"""
from __future__ import annotations

from functools import lru_cache
import math
import re

from search_intent import content_terms
from search_matching import forms, tokens

WEEKDAY_PATTERNS = (
    ("понедельник", re.compile(r"^понедельник")),
    ("вторник", re.compile(r"^вторник")),
    ("среда", re.compile(r"^сред")),
    ("четверг", re.compile(r"^четверг")),
    ("пятница", re.compile(r"^пятниц")),
    ("суббота", re.compile(r"^суббот")),
    ("воскресенье", re.compile(r"^воскресен")),
)
MONTH_ROOTS = (
    ("январ", "января"), ("феврал", "февраля"), ("март", "марта"),
    ("апрел", "апреля"), ("май", "мая"), ("мая", "мая"), ("мае", "мая"),
    ("маю", "мая"), ("маем", "мая"), ("июн", "июня"), ("июл", "июля"),
    ("август", "августа"), ("сентябр", "сентября"), ("октябр", "октября"),
    ("ноябр", "ноября"), ("декабр", "декабря"),
)
RELATIVE_DATES = {
    "сегодня": "сегодня",
    "завтра": "завтра",
    "послезавтра": "послезавтра",
    "неделю": "через_неделю",
    "месяц": "через_месяц",
}
POLITE_NEGATION_SKIP = frozenset({
    "подскажешь", "подскажите", "напомнишь", "напомните", "знаешь", "знаете",
    "скажешь", "скажите", "покажешь", "покажите", "могли", "мог", "можешь",
    "можно", "стоит", "нужно",
})
WEAK_ANCHOR_PREFIXES = (
    "вопрос", "тем", "пожалуйста", "талон", "прием", "встреч", "оплат",
    "посылк", "мастер", "брон", "заявк", "чек", "сумм", "врем", "мест",
    "день", "дня", "дней", "утр", "вечер", "обед", "работ", "назнач",
    "прошл", "прошел", "стоит", "стоил", "стоимост", "заказ", "клиник",
    "пункт", "вызов", "рублей", "рубль", "теме", "числ", "дням",
    "польз", "визит", "специалист", "ремонт", "гостиниц", "отел", "отдых",
    "котор", "тест", "запис", "урок", "каког", "каком", "каким", "каких",
    "какую", "какой", "какая", "какое", "какие", "контракт", "трек",
    "потрат", "пторат", "заезд", "выезд", "праздник", "вариант",
    "идея", "идеи", "идею", "идеей", "идее",
)
RU_SUFFIXES = (
    "иями", "ями", "ами", "иях", "ях", "ах", "ов", "ев", "ей", "ой", "ий", "ый",
    "ая", "яя", "ое", "ее", "ые", "ие", "ую", "юю", "ом", "ем", "ым", "им",
    "яются", "аются", "иться", "аться", "яться", "ться", "ишь", "ешь",
    "ение", "ения", "ению", "ением", "ении", "ание", "ания", "анию", "анием",
    "ании", "овать", "ировать", "ать", "ять", "ить", "еть", "уть", "ся",
    "ок", "ь", "а", "я", "ы", "и", "е", "о", "у", "ю",
)


@lru_cache(maxsize=8192)
def stem(word):
    """Small bounded Russian suffix stemmer for derivation/typo+inflection recall."""
    value = str(word or "").casefold().replace("ё", "е")
    if len(value) < 4 or not re.fullmatch(r"[а-я]+", value):
        return value
    for suffix in RU_SUFFIXES:
        if value.endswith(suffix) and len(value) - len(suffix) >= 3:
            return value[:-len(suffix)]
    return value


def is_weak_anchor(term):
    if any(ch.isdigit() for ch in term):
        return False
    return any(term.startswith(prefix) for prefix in WEAK_ANCHOR_PREFIXES)
CASE_CANONICAL = {
    "понедельник": "понедельник", "вторник": "вторник", "среда": "среда",
    "четверг": "четверг", "пятница": "пятница", "суббота": "суббота",
    "воскресенье": "воскресенье",
}


def normalize_text(text):
    if not isinstance(text, str):
        return ""
    return text.casefold().replace("ё", "е")


def token_list(text):
    return tokens(normalize_text(text))


def date_refs(text):
    """Canonical explicit date expressions; does not invent dates for 'когда'."""
    words = token_list(text)
    refs = set()
    for index, word in enumerate(words):
        if word in ("сегодня", "завтра", "послезавтра"):
            refs.add(word)
            continue
        if word == "неделю" and index and words[index - 1] == "через":
            refs.add("через_неделю")
            continue
        if word == "месяц" and index and words[index - 1] == "через":
            refs.add("через_месяц")
            continue
        for canonical, pattern in WEEKDAY_PATTERNS:
            if pattern.match(word):
                next_modifier = any(words[j].startswith("следующ")
                                    for j in range(max(0, index - 2), index))
                refs.add(("следующий:" if next_modifier else "") + canonical)
                break
        # Named months with optional day number are kept as explicit dates.
        for month_root, canonical_month in MONTH_ROOTS:
            if word.startswith(month_root):
                day_token = words[index - 1] if index and words[index - 1].isdigit() else ""
                refs.add(day_token + ":" + canonical_month)
                break
    return frozenset(refs)


def has_negation(text):
    words = token_list(text)
    for index, word in enumerate(words):
        if word == "не":
            following = words[index + 1] if index + 1 < len(words) else ""
            if following in POLITE_NEGATION_SKIP:
                continue
            return True
        if word in ("нет", "никогда"):
            return True
    return False


def codes_and_numbers(text):
    normalized = normalize_text(text)
    codes = frozenset(re.sub(r"[-_/]", "", match)
                      for match in re.findall(r"[a-zа-я]+\s*[-_/]?\s*\d+", normalized))
    numbers = frozenset(re.findall(r"(?<![a-zа-я0-9])\d+(?![a-zа-я0-9])", normalized))
    return codes, numbers


def _pos(term):
    from journal_nlp import morphology
    variants = morphology(term)
    if not variants:
        return ""
    best = max(variants, key=lambda value: value[-1])
    return str(best[1]) if isinstance(best, tuple) and len(best) > 1 else ""


def _match_tier(term, words, lemmas, stems=None):
    if term in words:
        return 0
    term_forms = forms(term)
    if term_forms & lemmas:
        return 1
    term_stem = stem(term)
    if stems is None:
        stems = frozenset(stem(word) for word in words | lemmas if len(word) >= 3)
    if term_stem in stems:
        return 1
    for word in words:
        if len(term) >= 5 and len(word) >= len(term) and word.startswith(term):
            return 2
        if len(word) >= 5 and len(term) >= len(word) and term.startswith(word):
            return 2
    if len(term) < 4:
        return 4
    cutoff = 2 if len(term) >= 9 else 1
    if len(term) >= 7:
        cutoff = max(cutoff, 2)
    choices = [word for word in words if abs(len(word) - len(term)) <= cutoff]
    from rapidfuzz.distance import DamerauLevenshtein
    best = None
    for word in choices:
        distance = DamerauLevenshtein.distance(term, word, score_cutoff=cutoff)
        if distance > cutoff:
            continue
        if distance / max(1, len(term)) > (0.25 if len(term) <= 5 else 0.30 if len(term) <= 8 else 0.34):
            continue
        if best is None or distance < best:
            best = distance
    # Typo combined with inflection: compare bounded Russian stems without
    # relaxing the edit/ratio thresholds used for full words.
    if best is None and len(term_stem) >= 5:
        for candidate_stem in stems:
            if len(candidate_stem) < 5 or abs(len(candidate_stem) - len(term_stem)) > cutoff:
                continue
            distance = DamerauLevenshtein.distance(term_stem, candidate_stem, score_cutoff=cutoff)
            if distance > cutoff:
                continue
            if distance / max(1, len(term_stem)) > (0.25 if len(term_stem) <= 5 else 0.30 if len(term_stem) <= 8 else 0.34):
                continue
            if best is None or distance < best:
                best = distance
                if best == 1:
                    break
    return 4 if best is None else 3


def query_profile(query):
    if not isinstance(query, str):
        query = ""
    terms = tuple(content_terms(query))
    anchors = []
    weak = []
    for term in terms:
        if is_weak_anchor(term):
            weak.append(term)
            continue
        pos = _pos(term)
        if (any(ch.isdigit() for ch in term) or re.search(r"[a-z]", term)
                or pos in ("NOUN", "ADJF", "PRTF", "NUMR", "UNKN", "LATN")):
            anchors.append(term)
        else:
            weak.append(term)
    codes, numbers = codes_and_numbers(query)
    strong = set(codes) | set(numbers)
    return {
        "text": str(query or "")[:2000],
        "terms": terms,
        "anchors": tuple(dict.fromkeys(anchors)),
        "weak": tuple(dict.fromkeys(weak)),
        "codes": codes,
        "numbers": numbers,
        "strong": frozenset(strong),
        "dates": date_refs(query),
        "negated": has_negation(query),
        "words": frozenset(token_list(query)),
    }


def candidate_profile(text):
    folded = normalize_text(text)
    words = frozenset(tokens(folded))
    lemmas = frozenset().union(*(forms(word) for word in words)) if words else frozenset()
    stems = frozenset(stem(word) for word in (words | lemmas)
                      if len(word) >= 4 and not is_weak_anchor(word))
    codes, numbers = codes_and_numbers(text)
    return {
        "text": str(text or ""),
        "folded": folded,
        "words": words,
        "lemmas": lemmas,
        "stems": stems,
        "codes": codes,
        "numbers": numbers,
        "dates": date_refs(text),
        "negated": has_negation(text),
    }


def extract_features(profile, candidate, semantic):
    """Return a fixed-order dict of bounded numeric features and veto flags."""
    words, lemmas = candidate["words"], candidate["lemmas"]
    stems = candidate.get("stems")
    term_tiers = [_match_tier(term, words, lemmas, stems) for term in profile["terms"]]
    anchor_tiers = [_match_tier(term, words, lemmas, stems) for term in profile["anchors"]]
    content_total = len(term_tiers)
    anchor_total = len(anchor_tiers)
    matched_content = sum(tier <= 3 for tier in term_tiers)
    exact_content = sum(tier == 0 for tier in term_tiers)
    lemma_content = sum(tier == 1 for tier in term_tiers)
    fuzzy_content = sum(tier == 3 for tier in term_tiers)
    matched_anchor = sum(tier <= 3 for tier in anchor_tiers)
    exact_anchor = sum(tier == 0 for tier in anchor_tiers)
    lemma_anchor = sum(tier == 1 for tier in anchor_tiers)
    fuzzy_anchor = sum(tier == 3 for tier in anchor_tiers)
    # Strong identifiers: all query alphanumeric codes/numbers must be present.
    cand_codes, cand_numbers = candidate["codes"], candidate["numbers"]
    strong_parts = set(profile["codes"]) | set(profile["numbers"])
    strong_missing = 0
    for value in strong_parts:
        if value in profile["codes"]:
            if value not in cand_codes:
                strong_missing += 1
        else:
            if value not in cand_numbers:
                strong_missing += 1
    # Date constraint: a query with explicit date requires that exact reference.
    query_dates = profile["dates"]
    cand_dates = candidate["dates"]
    if query_dates:
        date_match = len(query_dates & cand_dates) / len(query_dates)
        date_conflict = int(not (query_dates & cand_dates))
    else:
        date_match = 1.0
        date_conflict = 0
    negation_mismatch = int(bool(profile["negated"]) != bool(candidate["negated"]))
    qwords = profile["words"]
    union = qwords | words
    jaccard = len(qwords & words) / len(union) if union else 0.0
    features = {
        "semantic": float(semantic),
        "content_total": float(content_total),
        "content_match_ratio": matched_content / max(1, content_total),
        "content_exact_ratio": exact_content / max(1, content_total),
        "content_lemma_ratio": lemma_content / max(1, content_total),
        "content_fuzzy_ratio": fuzzy_content / max(1, content_total),
        "anchor_total": float(anchor_total),
        "anchor_match_ratio": matched_anchor / max(1, anchor_total),
        "anchor_exact_ratio": exact_anchor / max(1, anchor_total),
        "anchor_lemma_ratio": lemma_anchor / max(1, anchor_total),
        "anchor_fuzzy_ratio": fuzzy_anchor / max(1, anchor_total),
        "anchor_missing_ratio": (anchor_total - matched_anchor) / max(1, anchor_total),
        "strong_total": float(len(strong_parts)),
        "strong_missing_ratio": strong_missing / max(1, len(strong_parts)),
        "date_query": float(bool(query_dates)),
        "date_match": float(date_match),
        "negation_query": float(bool(profile["negated"])),
        "jaccard": float(jaccard),
        "query_words": float(max(1, len(qwords))),
        "candidate_words": float(max(1, len(words))),
    }
    vetoes = {
        "strong_id_conflict": bool(strong_missing),
        "date_conflict": bool(date_conflict),
        "negation_mismatch": bool(negation_mismatch),
    }
    return features, vetoes


# Calibrated on development split only (stem/derivation-aware v2 features);
# threshold 0.55 chosen on the separate calibration split (calibration non-veto
# negatives max 0.4537, positives min 0.7402) with margin for old-corpus
# regression recall.  The final holdout is never used for fitting or threshold selection.
FEATURE_ORDER = (
    "semantic", "anchor_match_ratio", "anchor_missing_ratio", "content_match_ratio",
    "jaccard", "content_fuzzy_ratio", "anchor_fuzzy_ratio",
)
WEIGHTS = (
    0.615211, 5.127335, -5.177895, 2.884997, 0.172855, 0.097576, 0.197096,
)
BIAS = -6.367287
THRESHOLD = 0.55


def linear_logit(features):
    return BIAS + sum(float(weight) * float(features.get(name, 0.0))
                      for name, weight in zip(FEATURE_ORDER, WEIGHTS))


def probability(features):
    logit = max(-30.0, min(30.0, linear_logit(features)))
    return 1.0 / (1.0 + 2.718281828459045 ** (-logit))


def assess(profile, candidate_text, semantic, *, lexical=False):
    """Return (accepted, decision_code, probability)."""
    candidate = candidate_text if isinstance(candidate_text, dict) else candidate_profile(candidate_text)
    try:
        semantic_value = float(semantic)
    except (TypeError, ValueError):
        semantic_value = 0.0
    if not math.isfinite(semantic_value):
        semantic_value = 0.0
    features, vetoes = extract_features(profile, candidate, semantic_value)
    if vetoes["strong_id_conflict"]:
        return False, "NOT_RELEVANT_ID_CONFLICT", 0.0
    if vetoes["date_conflict"]:
        return False, "NOT_RELEVANT_DATE_CONFLICT", 0.0
    if vetoes["negation_mismatch"]:
        return False, "NOT_RELEVANT_POLARITY", 0.0
    score = probability(features)
    if lexical:
        return True, "RELEVANT_LEXICAL", score
    if score >= THRESHOLD:
        return True, "RELEVANT", score
    return False, "LOW_CONFIDENCE", score
