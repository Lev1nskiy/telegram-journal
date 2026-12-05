"""Ограниченный выбор подтверждающих реплик и составных уточнений."""

import re


REFINEMENT_SEPARATOR = re.compile(r"\s*(?:[,;]|\b(?:а|и)\b)\s*", re.I)
UNRELIABLE_REFINEMENT = re.compile(
    r'[«»"“”!?]|\b(?:если|допустим|цитата|отбой|отмени|не|нет|точнее|то есть)\b', re.I)
TIME_MARKER = re.compile(
    r'\b(?:сегодня|завтра|послезавтра|через|до|к|после|когда|уже)\b|\d{1,2}[:.]\d{2}', re.I)


def deadline_fragments(text):
    if len(text) > 600 or UNRELIABLE_REFINEMENT.search(text):
        return ()
    chunks = tuple(part.strip().strip(".") for part in REFINEMENT_SEPARATOR.split(text) if part.strip(" ."))
    return chunks if 2 <= len(chunks) <= 4 and all(TIME_MARKER.search(part) for part in chunks) else ()


def reply_or_topic_score(*, explicit, overlap, age, window=3600):
    """Не выбирает соседнюю реплику без reply или тематического подтверждения."""
    if explicit:
        return 100
    if age > window or not overlap:
        return None
    return overlap * 4 + max(0, 2 - age / 1800)
