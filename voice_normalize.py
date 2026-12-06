"""Служебная нормализация ASR, сохраняющая исходный смысл и отрицания."""
import re
import unicodedata

LEADING_HESITATION = re.compile(r"^(эм|м-м)(?:[ \t]+\1)+(?=[ \t,]|$)", re.I)
HORIZONTAL_SPACE = re.compile(r"[^\S\r\n]+")


def normalize_transcript(text):
    # NFC сохраняет цифры, знаки и исходные различимые буквы.
    text = unicodedata.normalize("NFC", text).replace("\r\n", "\n").replace("\r", "\n")
    text = HORIZONTAL_SPACE.sub(" ", text).strip()
    return LEADING_HESITATION.sub(r"\1", text)
