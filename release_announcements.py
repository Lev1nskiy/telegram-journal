"""Детерминированные пользовательские объявления из проверенных Release Notes."""
import hashlib
from html import escape
import json
from pathlib import Path
import re

MODES = ("compact", "standard", "detailed")
NOTE_FIELDS = {"format", "version", "title", "date", "features", "changes", "fixes", "limitations", "actions", "commit_binding"}


def version_key(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d+\.\d+\.\d+(?:\.\d+)?(?: RC|-journal)?", value):
        raise ValueError("Нужна версия релиза, например 2.4.8 RC")
    return value.removesuffix(" RC").removesuffix("-journal")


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


def _trim_bullet(value, limit=160):
    if len(value) <= limit:
        return value
    cut = value[:limit - 1].rsplit(" ", 1)[0].rstrip(" ,;:-")
    return (cut if len(cut) >= limit // 2 else value[:limit - 1].rstrip()) + "…"


def _format_date(value):
    year, month, day = value.split("-")
    return f"{day}.{month}.{year}"


def _plural(count, one, few, many):
    if 11 <= count % 100 <= 14:
        return f"{count} {many}"
    if count % 10 == 1:
        return f"{count} {one}"
    if 2 <= count % 10 <= 4:
        return f"{count} {few}"
    return f"{count} {many}"


def _format_bullet(value, *, max_len=None):
    text = _trim_bullet(value, max_len) if max_len else value
    if ": " in text:
        prefix, rest = text.split(": ", 1)
        if 3 <= len(prefix) <= 48 and "://" not in prefix and "\n" not in prefix and rest:
            return "• <b>" + escape(prefix) + "</b> — " + escape(rest)
    return "• " + escape(text)


def _announcement_header(notes, *, verified=False):
    header = (
        "🚀 <b>Telegram Journal</b> · <code>" + escape(notes["version"]) + "</code>\n"
        "<i>" + escape(notes["title"]) + "</i> · " + _format_date(notes["date"])
    )
    blocks = [header]
    if verified:
        blocks.append("✅ Обновление успешно установлено.")
    return blocks


def generate(notes, mode="standard", *, verified=False, release_commit=None):
    validate_notes(notes)
    if mode not in MODES:
        raise ValueError("Неизвестный режим объявления")
    if verified and (not isinstance(release_commit, str) or not re.fullmatch(r"[0-9a-f]{40}", release_commit)):
        raise ValueError("Подтверждённому объявлению нужен коммит Deployment Event")
    blocks = _announcement_header(notes, verified=verified)
    limits = {"compact": 1, "standard": 3, "detailed": 10}
    limit = limits[mode]
    sections = [
        ("⬆️ <b>Что нового</b>", notes["features"] + notes["changes"], False),
        ("⚙️ <b>Исправления</b>", notes["fixes"], False),
    ]
    if mode != "compact":
        sections += [
            ("→ <b>Что нужно сделать</b>", notes["actions"], False),
            ("ℹ️ <b>Известные ограничения</b>", notes["limitations"], True),
        ]
    for label, values, expandable in sections:
        if values:
            tag = "<blockquote expandable>" if expandable else "<blockquote>"
            body = "\n".join(_format_bullet(v) for v in values[:limit])
            blocks.append(label + "\n" + tag + body + "</blockquote>")
    text = "\n\n".join(blocks)
    if len(text.encode("utf-16-le")) // 2 > 4096:
        raise ValueError("Объявление превышает размер Telegram; сократите Release Notes")
    return {"text": text, "parse_mode": "HTML"}


def build_announcement_views(notes, mode="standard", *, verified=False, release_commit=None):
    full_payload = generate(notes, "detailed", verified=verified, release_commit=release_commit)
    if mode not in MODES:
        raise ValueError("Неизвестный режим объявления")
    blocks = _announcement_header(notes, verified=verified)
    changes_all = notes["features"] + notes["changes"]
    highlights = changes_all[:1 if mode == "compact" else 2]
    fix_highlights = notes["fixes"][:0 if mode == "compact" else 1]
    if highlights:
        blocks.append(
            "⬆️ <b>Что нового</b>\n<blockquote>"
            + "\n".join(_format_bullet(v, max_len=120) for v in highlights)
            + "</blockquote>"
        )
    if fix_highlights:
        blocks.append(
            "⚙️ <b>Исправления</b>\n<blockquote>"
            + "\n".join(_format_bullet(v, max_len=120) for v in fix_highlights)
            + "</blockquote>"
        )
    extra_changes = len(changes_all) - len(highlights)
    extra_fixes = len(notes["fixes"]) - len(fix_highlights)
    has_extra = (
        extra_changes > 0
        or extra_fixes > 0
        or bool(notes["actions"])
        or bool(notes["limitations"])
        or any(len(v) > 120 for v in highlights + fix_highlights)
    )
    if not has_extra:
        return full_payload, None
    parts = []
    if extra_changes > 0:
        parts.append(_plural(extra_changes, "изменение", "изменения", "изменений"))
    if extra_fixes > 0:
        parts.append(_plural(extra_fixes, "исправление", "исправления", "исправлений"))
    if notes["actions"] or notes["limitations"]:
        parts.append("детали")
    if len(parts) > 1:
        footer = f"<i>Ещё {', '.join(parts[:-1])} и {parts[-1]} — нажмите «Подробнее».</i>"
    elif len(parts) == 1:
        footer = f"<i>Ещё {parts[0]} — нажмите «Подробнее».</i>"
    else:
        footer = "<i>Полный список изменений и деталей — нажмите «Подробнее».</i>"
    blocks.append(footer)
    short_text = "\n\n".join(blocks)
    if len(short_text.encode("utf-16-le")) // 2 > 4096:
        raise ValueError("Объявление превышает размер Telegram; сократите Release Notes")
    return {"text": short_text, "parse_mode": "HTML"}, full_payload
