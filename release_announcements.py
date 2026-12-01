"""Детерминированные пользовательские объявления из проверенных Release Notes."""
import hashlib
from html import escape
import json
from pathlib import Path
import re

MODES = ("compact", "standard", "detailed")
NOTE_FIELDS = {"format", "version", "title", "date", "features", "changes", "fixes", "limitations", "actions", "commit_binding"}


def version_key(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d+\.\d+\.\d+(?:\.\d+)?(?: RC)?", value):
        raise ValueError("Нужна версия релиза, например 2.4.8 RC")
    return value.removesuffix(" RC")


def validate_notes(notes):
    if not isinstance(notes, dict) or set(notes) != NOTE_FIELDS or notes.get("format") != 1:
        raise ValueError("Неверная структура Release Notes")
    version_key(notes["version"])
    if notes["commit_binding"] != "DEPLOYMENT_VERIFIED":
        raise ValueError("Коммит Release Notes должен связываться проверенным Deployment Event")
    if not isinstance(notes["date"], str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", notes["date"]):
        raise ValueError("Неверная дата Release Notes")
    if not isinstance(notes["title"], str) or not 1 <= len(notes["title"]) <= 120:
        raise ValueError("Неверное название релиза")
    for field in ("features", "changes", "fixes", "limitations", "actions"):
        values = notes[field]
        if not isinstance(values, list) or len(values) > 10 or any(not isinstance(v, str) or not 1 <= len(v) <= 200 for v in values):
            raise ValueError("Неверный раздел Release Notes: " + field)
    if not any(notes[k] for k in ("features", "changes", "fixes")):
        raise ValueError("Release Notes не содержат пользовательских изменений")
    return notes


def load_notes(path=None, version=None, expected_digest=None):
    path = Path(path) if path is not None else Path(__file__).with_name("release_notes.json")
    if path.is_symlink() or path.stat().st_size > 32768:
        raise ValueError("Недопустимый файл Release Notes")
    data = path.read_bytes()
    if expected_digest is not None and hashlib.sha256(data).hexdigest() != expected_digest:
        raise ValueError("Нарушена целостность Release Notes")
    notes = validate_notes(json.loads(data))
    if version is not None and version_key(notes["version"]) != version_key(version):
        raise ValueError("Release Notes для запрошенной версии отсутствуют")
    return notes


def generate(notes, mode="standard", *, verified=False, release_commit=None):
    validate_notes(notes)
    if mode not in MODES:
        raise ValueError("Неизвестный режим объявления")
    if verified and (not isinstance(release_commit, str) or not re.fullmatch(r"[0-9a-f]{40}", release_commit)):
        raise ValueError("Подтверждённому объявлению нужен коммит Deployment Event")
    title = "🚀 <b>Telegram Journal " + escape(notes["version"]) + "</b>"
    blocks = [title]
    if verified:
        blocks.append("Обновление успешно установлено.")
    limits = {"compact": 1, "standard": 3, "detailed": 10}
    limit = limits[mode]
    sections = (("Что нового", notes["features"] + notes["changes"]), ("Исправления", notes["fixes"]))
    if mode != "compact":
        sections += (("Что нужно сделать", notes["actions"]), ("Известные ограничения", notes["limitations"]))
    for label, values in sections:
        if values:
            blocks.append("<b>" + label + "</b>\n" + "\n".join("• " + escape(v) for v in values[:limit]))
    text = "\n\n".join(blocks)
    if len(text.encode("utf-16-le")) // 2 > 4096:
        raise ValueError("Объявление превышает размер Telegram; сократите Release Notes")
    return {"text": text, "parse_mode": "HTML"}
