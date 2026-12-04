"""Служебная нормализация ASR, сохраняющая исходный смысл и отрицания."""
import re
import unicodedata

REPEATED_FILLER = re.compile(r"\b(ну|эм|м-м)(?:\s+\1){1,4}\b", re.I)
WHITESPACE = re.compile(r"[ \t\n\r]+")


def normalize_transcript(text):
    # NFC сохраняет цифры, знаки и исходные различимые буквы.
    text = unicodedata.normalize("NFC", text)
    text = WHITESPACE.sub(" ", text).strip()
    return REPEATED_FILLER.sub(r"\1", text)
