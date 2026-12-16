"""Версионируемые юридические документы и реестр согласий Story Insights."""
from __future__ import annotations

import hashlib
from pathlib import Path

POLICY_VERSION = "1.0"
CONSENT_VERSION = "1.0"
FEATURE = "story_insights"
OPERATOR_NAME = "Филимонов Станислав Дмитриевич"
OPERATOR_ADDRESS = "Таганрог, ул. Петровская 104Б"
OPERATOR_EMAIL = "nemowectern@gmail.com"
SUPPORT_URL = "https://t.me/mainvibecode"

LEGAL_DIR = Path(__file__).resolve().parent / "docs" / "legal"
POLICY_PATH = LEGAL_DIR / "STORY_INSIGHTS_PRIVACY_POLICY_RU.md"
CONSENT_PATH = LEGAL_DIR / "STORY_INSIGHTS_PERSONAL_DATA_CONSENT_RU.md"


def _load(path: Path) -> tuple[str, str]:
    raw = path.read_bytes()
    text = raw.decode("utf-8")
    if not text.strip():
        raise ValueError("LEGAL_DOCUMENT_EMPTY")
    return text, hashlib.sha256(raw).hexdigest()


POLICY_TEXT, POLICY_SHA256 = _load(POLICY_PATH)
CONSENT_TEXT, CONSENT_SHA256 = _load(CONSENT_PATH)

POLICY_TITLE = "Политика обработки и защиты персональных данных Story Insights"
CONSENT_TITLE = "Согласие на обработку персональных данных Story Insights"


def utf16_units(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def document_chunks(text: str, limit: int = 3900) -> list[str]:
    """Разбивает полный документ на сообщения Telegram без потери текста."""
    if utf16_units(text) <= limit:
        return [text]
    chunks: list[str] = []
    current = ""
    used = 0
    for line in text.splitlines(keepends=True):
        line_units = utf16_units(line)
        if line_units > limit:
            if current:
                chunks.append(current.rstrip("\r\n"))
                current, used = "", 0
            piece = ""
            piece_units = 0
            for char in line:
                units = 1 if ord(char) <= 0xFFFF else 2
                if piece and piece_units + units > limit:
                    chunks.append(piece)
                    piece, piece_units = "", 0
                piece += char
                piece_units += units
            current, used = piece, piece_units
            continue
        if current and used + line_units > limit:
            chunks.append(current.rstrip("\r\n"))
            current, used = "", 0
        current += line
        used += line_units
    if current.strip():
        chunks.append(current.rstrip("\r\n"))
    return [chunk for chunk in chunks if chunk]


def document_identity() -> dict:
    return {
        "policy_version": POLICY_VERSION,
        "policy_sha256": POLICY_SHA256,
        "consent_version": CONSENT_VERSION,
        "consent_sha256": CONSENT_SHA256,
        "feature": FEATURE,
    }
