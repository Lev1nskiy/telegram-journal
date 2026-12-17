"""Bounded typo/ASR-spelling repair for command verbs and common task objects.

Only a small command/object vocabulary is considered; replacements require a
high edit similarity (or a documented common reduced spelling), so ordinary
conversation words are left untouched.  The repaired text is only used as a
conservative second chance when the normal decision is IGNORE.
"""

from __future__ import annotations

from functools import lru_cache
import re

from journal_nlp import normalize

# Canonical command verbs, infinitive/imperative stems and common task objects.
_VOCAB = {
    "купи", "купить", "позвони", "позвонить", "забери", "забрать", "отправь",
    "отправить", "скинь", "скинуть", "пришли", "прислать", "оплати", "оплатить",
    "проверь", "проверить", "подготовь", "подготовить", "подпиши", "подписать",
    "закажи", "заказать", "оформи", "оформить", "уточни", "уточнить",
    "заполни", "заполнить", "разбери", "разобрать", "согласуй", "согласовать",
    "забронируй", "забронировать", "запиши", "записать", "найди", "найти",
    "загрузи", "загрузить", "сдай", "сдать", "отвези", "отвезти",
    "приготовь", "приготовить", "вышли", "выслать", "почини", "починить",
    "сверь", "сверить", "обнови", "обновить", "напомни", "напомнить",
    "не", "забудь", "забыть", "прошу", "поручаю", "нужно", "надо", "должен",
    "принеси", "принести", "отнеси", "отнести", "передай", "передать",
    "договорись", "договориться", "проверь", "закажи", "выясни", "выяснить",
    "попроси", "попросить", "сообщи", "сообщить", "перезвони", "перезвонить",
    "распечатай", "распечатать", "вынеси", "вынести", "убери", "убрать",
    "переведи", "перевести", "свари", "сварить", "покорми", "покормить",
    "вызови", "вызвать", "запиши", "записать", "почини", "починить",
    "сверь", "сверить", "приготовь", "приготовить", "загрузи", "загрузить",
    "отвези", "отвезти", "вышли", "выслать", "оформи", "оформить",
    "забронируй", "забронировать", "подпиши", "подписать", "отправь", "отправить",
    "позвони", "позвонить", "забери", "забрать", "пришли", "прислать",
    "скинь", "скинуть", "оплати", "оплатить", "купи", "купить", "проверь",
    "проверить", "найди", "найти", "сдай", "сдать", "закажи", "заказать",
    "отчёт", "отчет", "документы", "договор", "посылку", "посылка", "хлеб",
    "молоко", "интернет", "сервер", "презентацию", "презентация", "акт",
    "канцтовары", "пропуск", "анкету", "анкета", "график", "переговорную",
    "клиента", "таблицу", "таблица", "билеты", "лекарства", "справки",
    "смету", "резюме", "контакты", "баланс", "штраф", "счёт", "счет",
    "фото", "фотку", "файл", "подтверждение", "приглашение", "письмо",
    "заказ", "телефон", "номер", "ключи", "встречу", "сроки", "оплату",
    "доставку", "работу", "задачу", "проверку", "посылку", "посылки",
    "маме", "мама", "врачу", "врач", "сервис", "банк", "клиенту",
}

# Common phonetically reduced colloquial spellings that are too far from the
# canonical form for Levenshtein distance 2 but unambiguous in context.
_ALIASES = {
    "пазани": "позвони",
    "пазвани": "позвони",
    "пазаните": "позвоните",
    "пазваните": "позвоните",
    "пазваню": "позвоню",
    "пазанить": "позвонить",
    "зобери": "забери",
    "зоберии": "забери",
    "забири": "забери",
    "заберай": "забирай",
    "куппи": "купи",
    "куппиь": "купи",
    "купиь": "купи",
    "афарми": "оформи",
    "оформь": "оформи",
    "офармли": "оформи",
    "атправь": "отправь",
    "отправьь": "отправь",
    "атправте": "отправьте",
    "атправить": "отправить",
    "праверить": "проверить",
    "праверитьь": "проверить",
    "правери": "проверь",
    "праверий": "проверь",
    "оплоти": "оплати",
    "оплотить": "оплатить",
    "оплатиь": "оплати",
    "падгатовь": "подготовь",
    "падготовить": "подготовить",
    "подгатовь": "подготовь",
    "скень": "скинь",
    "скиньь": "скинь",
    "скинутьь": "скинуть",
    "напимни": "напомни",
    "напомниь": "напомни",
    "напиши": "напиши",
}


@lru_cache(maxsize=2048)
def _closest(word):
    if len(word) < 4 or word in _VOCAB:
        return None
    if word in _ALIASES:
        return _ALIASES[word]
    # Never rewrite a word that is already a confident ordinary Russian form:
    # doing so turned "Сделай" into "сдай" and past "позвонил" into "позвони".
    try:
        from journal_nlp import morphology
        forms = morphology(word)
        if forms and forms[0][-1] >= 0.5:
            return None
    except Exception:
        return None
    try:
        from rapidfuzz import distance as rf_distance
        from rapidfuzz import fuzz, process
    except Exception:
        return None
    # Bound the candidate list cheaply by length to keep this deterministic and
    # fast on long messages; vocabulary is small and lru_cached per token.
    candidates = [v for v in _VOCAB if abs(len(v) - len(word)) <= 3]
    if not candidates:
        return None
    best = process.extractOne(word, candidates, scorer=fuzz.ratio, score_cutoff=78)
    if not best:
        return None
    candidate, score = best[0], best[1]
    d = rf_distance.Levenshtein.distance(word, candidate)
    limit = 1 if len(word) <= 5 else 2 if len(word) <= 8 else 3
    if d <= limit and score >= (82 if len(word) <= 5 else 74):
        return candidate
    return None


def repair(text):
    """Return (repaired_text, changed) with only high-confidence corrections."""
    if not isinstance(text, str) or not text or len(text) > 2000:
        return text, False
    pieces = []
    last = 0
    changed = False
    for match in re.finditer(r"[а-яёa-z]+", text, re.I):
        word = match.group(0)
        low = normalize(word)
        if low in _VOCAB or len(low) < 4:
            continue
        # Command/object repair targets Cyrillic task words; skipping
        # ASCII-only tokens avoids importing the fuzzy matcher for ordinary
        # synthetic/English chatter and keeps the rescue path cheap.
        if not any("а" <= ch <= "я" for ch in low):
            continue
        replacement = _closest(low)
        if replacement and replacement != low:
            pieces.append(text[last:match.start()])
            pieces.append(replacement)
            last = match.end()
            changed = True
    if not changed:
        return text, False
    pieces.append(text[last:])
    return "".join(pieces), True
