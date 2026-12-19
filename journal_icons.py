"""Служебные иконки интерфейса из проверяемого каталога tgiosicons.

Единственный источник оформления: централизованный реестр и общий
преобразователь сообщений/кнопок. Unicode остаётся только резервным
значением, когда Custom Emoji недоступны, и никогда не добавляется рядом
с уже применённой Custom Emoji-иконкой.
"""
from copy import deepcopy
from dataclasses import dataclass
from html import escape
import json
import os
from pathlib import Path
import re
import time
from types import MappingProxyType
import unicodedata


PACK = "tgiosicons"
MODES = ("AUTO", "IOS", "STANDARD")
FALLBACK = MappingProxyType(dict(
    home="⌂", journal="📓", search="🔍", deep_search="🔎", memory="🧠", tasks="📋",
    reminders="🔔", clock="🕒", calendar="📅", user="👤", contacts="💬", favorite="⭐",
    recent="🕘", file="📁", photo="🖼", video="🎞", audio="🎧", document="📄",
    download="⬇️", export="📤", settings="⚙️", notifications="🔔", broadcast="📣",
    shield="🛡", privacy="🔒", edit="✏️", delete="🗑", history="↺", refresh="🔄",
    back="←", forward="→", expand="↓", collapse="↑", filter="📎", check="✓",
    warning="⚠️", error="❌", info="ℹ️", loading="⏳", empty="○", statistics="📊",
    update="⬆️", source="🔗", exact="🎯", morning="☀️", archive="🗃", files="📁", success="✓",
))
# Семантические синонимы не создают новых custom_emoji_id: они указывают
# на уже проверенную запись каталога.
ALIASES = MappingProxyType({
    "incoming": "journal", "message": "journal", "chat": "contacts", "chats": "contacts",
    "play": "forward", "resume": "forward", "active": "forward", "pause": "clock",
    "overdue": "warning", "today": "calendar", "scheduled": "calendar", "upcoming": "calendar",
    "days": "calendar", "period": "calendar", "time": "clock", "timezone": "clock",
    "preview": "info", "history": "history", "stats": "statistics", "audience": "contacts",
    "create": "update", "home": "home", "update": "update", "cancel": "back",
})
DIGITS = re.compile(r"[1-9][0-9]{0,19}", re.ASCII)
SERVICE_HEADINGS = {
    "Story Insights": "statistics", "Голосовое": "audio", "Память": "memory", "Ошибка": "error",
    "Deep Search": "search",
    "Результаты поиска": "search",
    "Выбрать диалог": "contacts",
    "Настройки поиска": "settings",
    "Настройки · Внешний вид": "settings",
    "Файлы": "files",
    "Сообщение изменено": "edit",
    "Удалённое сообщение": "delete",
    "Утренняя сводка": "morning",
    "Voice": "audio",
    "Задачи": "tasks",
    "Экспорт": "export",
    "Журнал": "journal",
    "Настройки": "settings",
}
# Действие callback-кнопки -> семантическая иконка. Динамические списки
# (chat.*, файлы, пользователи) намеренно не получают иконку по одному
# лишь совпадению первого эмодзи в имени.
BUTTON_ACTIONS = {
    "pick": "search", "open": "source", "stop": "warning", "preview": "info",
    "voice": "audio", "detail.transcript": "audio",
    "detail.message": "source", "view": "tasks",
    "brief.toggle": "morning", "brief.time": "clock", "brief.timezone": "clock",
    "brief.days": "calendar", "brief.empty": "empty", "brief.late": "clock",
    "brief.preview": "info",
    "nav.search": "search", "detail.prev": "back", "detail.next": "forward",
    "context": "contacts", "chats": "contacts", "directory.input": "search",
    "directory.favorite": "favorite", "directory.star": "favorite",
    "directory.alias": "edit", "directory.recent": "recent", "directory.prev": "back",
    "directory.next": "forward", "period": "calendar", "filters": "filter",
    "mode.hybrid": "search", "mode.semantic": "memory", "mode.exact": "exact",
    "search_settings": "settings", "nav.files": "file", "nav.tasks": "tasks",
    "nav.settings": "settings", "detail.source": "source", "detail.context": "contacts",
    "results": "back", "results.next": "forward", "history": "history", "brief.open": "morning",
    "nav.scoped": "search", "nav.source": "source", "nav.related": "contacts",
    "next": "forward", "prev": "back", "back": "back", "reset": "refresh",
    "download": "download", "toggle": "expand", "confirm": "check", "done": "check",
    "cancel": "back", "due": "calendar", "snooze": "clock", "correct": "success",
    "false_positive": "warning", "nav.file_chat": "contacts",
    "view.all": "tasks", "view.today": "calendar", "view.overdue": "warning",
    "view.scheduled": "calendar", "view.summary": "statistics",
    "detail.context": "contacts", "context.prev": "back", "context.next": "forward",
    "edit": "edit", "select": "tasks", "delete": "delete", "compare": "info",
    "version": "history", "page": "forward", "file": "files", "files": "files",
    "type": "filter", "toggle": "expand",
    "broadcast.home": "home", "broadcast.create": "update", "broadcast.update": "update",
    "broadcast.active": "forward", "broadcast.scheduled": "calendar",
    "broadcast.history": "history", "broadcast.stats": "statistics",
    "broadcast.audience": "contacts", "broadcast.settings": "settings",
    "broadcast.refresh": "refresh", "broadcast.status": "statistics",
    "broadcast.pause": "clock", "broadcast.resume": "forward",
    "broadcast.cancel": "back", "broadcast.confirm": "check", "broadcast.edit": "edit",
    "broadcast.schedule": "calendar", "broadcast.button": "source",
    "broadcast.resend": "refresh", "broadcast.duplicate": "update",
    "broadcast.compact": "tasks", "broadcast.standard": "tasks", "broadcast.detailed": "tasks",
    "broadcast.expand": "expand", "broadcast.collapse": "collapse", "broadcast.back": "back",
    "menu.home": "home", "menu.create": "update", "menu.update": "update",
    "menu.active": "forward", "menu.scheduled": "calendar", "menu.history": "history",
    "menu.stats": "statistics", "menu.audience": "contacts", "menu.settings": "settings",
    "menu.refresh": "refresh",
    "task.done": "check", "task.snooze": "clock", "task.edit": "edit",
    "task.cancel": "back", "task.confirm": "check", "task.correct": "success",
    "task.false_positive": "warning",
    "story.connect": "check", "story.cancel": "back", "story.revoke": "warning",
}
CALLBACK = re.compile(r"(?:ds|ju|jb):[0-9a-f]{12}:[0-9]{1,8}:([a-z0-9_.-]{1,39})")
PLATFORM_BUTTONS = {"Мои чаты": "contacts", "Выбрать диалог": "contacts", "Родные настройки Telegram": "settings"}
CARD_ICONS = {"digest": "morning", "home": "home", "edit": "edit", "deleted": "delete",
              "task": "tasks", "tasks": "tasks", "settings": "settings",
              "results": "search", "briefing": "morning", "prompt": "info"}
# Устаревшие шаблоны сообщений могли содержать Unicode-эмодзи в начале строки
# или в подписи кнопки. Сопоставление ведёт к записям реестра; неизвестные
# служебные эмодзи удаляются из шаблонов при аудите, а не дописываются рядом.
GLYPH_KEYS = MappingProxyType({
    "⌂": "home", "📓": "journal", "📄": "document", "📨": "journal", "🧠": "memory",
    "💡": "memory", "📋": "tasks", "🗂": "tasks", "📌": "tasks", "🔔": "notifications",
    "⏰": "reminders", "🕒": "clock", "🕓": "clock", "🕖": "clock", "⏱": "clock",
    "📅": "calendar", "📆": "calendar", "👤": "user", "💬": "contacts", "👥": "contacts",
    "⭐": "favorite", "★": "favorite", "🕘": "recent", "📁": "files", "📂": "file",
    "🖼": "photo", "🎞": "video", "📷": "video", "🎧": "audio", "🎤": "audio",
    "⬇": "download", "⬆": "update", "📤": "export", "📥": "archive", "🗃": "archive",
    "📣": "broadcast", "📢": "broadcast", "🚀": "broadcast", "⚙": "settings",
    "🛡": "shield", "🔒": "privacy", "✏": "edit", "🗑": "delete", "↺": "history",
    "↩": "history", "🔄": "refresh", "🔁": "refresh", "↑": "collapse", "↓": "expand",
    "←": "back", "→": "forward", "📎": "filter", "🎛": "filter", "✓": "check",
    "✅": "success", "⚠": "warning", "❗": "warning", "❌": "error", "ℹ": "info",
    "⏳": "loading", "⌛": "loading", "○": "empty", "⚪": "empty", "📊": "statistics",
    "🎯": "exact", "🏷": "deep_search", "☀": "morning", "🔗": "source",
    "👁": "info", "🌍": "clock", "📝": "edit", "🔎": "search", "🔍": "search",
    "🔴": "warning", "🟡": "tasks", "🟢": "success",
})
# Служебные обозначения, которым нет подходящей иконки в выбранном наборе,
# удаляются из подписей кнопок/строк шаблонов, чтобы не смешивать стили.
DROP_GLYPHS = frozenset(("➕", "▶", "⏸", "✖", "🔴", "🟡", "🟢", "📌", "🚀", "📝", "📆"))
_EDGE_GLYPHS = tuple(sorted({
    *(g for g in GLYPH_KEYS), *(g + "\ufe0f" for g in GLYPH_KEYS),
    *(g for g in DROP_GLYPHS), *(g + "\ufe0f" for g in DROP_GLYPHS),
    "⭐", "★", "✓", "○", "⚙️", "✏️", "🗑️", "⚠️", "⬆️", "⬇️", "⏰", "⌛️", "❤️",
    "☀️", "⏱", "🏷", "🟡", "🟢", "🔴", "📩", "📨", "🗂️", "🕓", "🕒", "🕖",
    "‹", "›", "«", "»",
}, key=len, reverse=True))
_EDGE_RE = re.compile(r"(?:" + "|".join(re.escape(g) for g in _EDGE_GLYPHS) + r")\ufe0f?")
_PROTECTED_RE = re.compile(r"<(/?)(blockquote|pre|code|a)(?:\s[^>]*)?>", re.IGNORECASE)
_BOLD_RE = re.compile(r"^(?P<indent>[ \t]*)(?P<bold><(?:b|strong)>)?[ \t]*$")
PLAIN_ICONS = (
    (("ошибка", "не удалось", "Telegram отклонил"), "error"),
    (("не подключено", "недоступно", "проверь"), "warning"),
    (("запрошен экспорт", "экспорт"), "export"),
    (("готово", "сохранено"), "success"),
    (("архив", "обнаруженные диалоги"), "archive"),
    (("файлы",), "files"),
    (("voice", "голосовое"), "audio"),
    (("Story Insights",), "statistics"),
    (("подключение story insights недоступно",), "warning"),
    (("вход подтверждён",), "success"),
    (("подключение отменено",), "back"),
    (("срок входа истёк",), "warning"),
    (("обновление",), "update"),
    (("напоминание",), "reminders"), (("задача",), "tasks"),
    (("журнал", "journal"), "journal"),
)


@dataclass(frozen=True)
class Icon:
    key: str
    fallback: str
    custom_id: str | None = None
    sticker_emoji: str | None = None
    source: str | None = None
    checked: bool = False
    adaptive: bool = False


def glyph(key):
    return FALLBACK.get(ALIASES.get(key, key), FALLBACK.get(key, "ℹ️"))


def heading(key, label):
    return "<b>" + escape(glyph(key) + " " + label) + "</b>"


def service_label(key, label):
    return glyph(key) + " " + label


def _normalize_glyph(glyph_text):
    return glyph_text.replace("\ufe0f", "")


def glyph_key(glyph_text):
    if not isinstance(glyph_text, str):
        return None
    normalized = _normalize_glyph(glyph_text)
    for candidate in (glyph_text, normalized, normalized + "\ufe0f"):
        if candidate in GLYPH_KEYS:
            return GLYPH_KEYS[candidate]
    return None


def service_icon(text):
    start = str(text).casefold()
    for prefixes, key in PLAIN_ICONS:
        if start.startswith(tuple(v.casefold() for v in prefixes)):
            return key
    stripped = str(text).lstrip()
    match = _EDGE_RE.match(stripped)
    if match:
        key = glyph_key(match.group(0))
        if key:
            return key
    return "info"


def callback_action(data):
    if not isinstance(data, str) or len(data) > 200:
        return ""
    parts = data.split(":")
    if parts[0]=="jx" and len(parts)==3:
        return {"start":"home","back":"back","dialogs":"contacts","help":"info","stories":"statistics"}.get(parts[2],parts[2])
    if parts[0] in ("ds", "ju", "jb"):
        if len(parts) >= 4 and re.fullmatch("[0-9a-f]{12}", parts[1]):
            return parts[3]
        if len(parts) >= 4 and parts[0] == "jb":
            return parts[-1]
    if parts[0] in ("jbc", "jbm"):
        if parts[0] == "jbc" and len(parts) >= 5:
            return "broadcast." + parts[4]
        if parts[0] == "jbm" and len(parts) >= 4:
            page = parts[2]
            if page in ("home", "create", "update", "active", "scheduled", "history",
                        "stats", "audience", "settings", "refresh"):
                return "menu." + page
            return ""
    if parts[0] == "jbp" and len(parts) == 3 and re.fullmatch("[0-9a-f]{12}", parts[1]):
        if parts[2] == "full":
            return "broadcast.expand"
        if parts[2] == "short":
            return "broadcast.collapse"
        return ""
    if parts[0] == "jm" and len(parts) >= 2:
        return "task." + parts[1]
    if parts[0] == "sl" and len(parts) == 3 and re.fullmatch("[0-9a-f]{12}", parts[1]):
        if parts[2] in ("connect", "accept"):
            return "story.connect"
        if parts[2] in ("cancel", "revoke"):
            return "story." + parts[2]
    return ""


def action_icon(action):
    if not action:
        return None
    key = BUTTON_ACTIONS.get(action)
    if key is not None:
        return key
    if action.startswith("toggle."):
        return "filter"
    if action.startswith("digest."):
        return None
    return BUTTON_ACTIONS.get(action.split(".", 1)[0])


def _strip_edges(label):
    """Убирает служебный Unicode-эмодзи с краёв подписи кнопки."""
    working = label
    original = label
    for _ in range(3):
        working = working.strip()
        changed = False
        match = _EDGE_RE.match(working)
        if match and match.start() == 0:
            working = working[match.end():].lstrip(" \t")
            changed = True
        match = None
        for candidate in re.finditer(r"(?:" + "|".join(re.escape(g) for g in _EDGE_GLYPHS) + r")\ufe0f?$", working):
            match = candidate
        if match:
            working = working[:match.start()].rstrip(" \t")
            changed = True
        if not changed:
            break
    return working or original


def _leading_glyph(label):
    stripped = label.lstrip(" \t")
    match = _EDGE_RE.match(stripped)
    if not match or match.start() != 0:
        return None
    return match.group(0)


class EmojiRegistry:
    def __init__(self, custom=None):
        self.entries = MappingProxyType({name.upper(): (custom or {}).get(name, Icon(name, value))
                                         for name, value in FALLBACK.items()})

    def custom(self, key):
        if not isinstance(key, str):
            return None
        name = key.upper()
        if name not in self.entries and key.lower() in ALIASES:
            name = ALIASES[key.lower()].upper()
        entry = self.entries.get(name)
        return entry if entry and entry.checked else None

    @classmethod
    def from_catalog(cls, document):
        if document.get("source") != PACK or document.get("format") != 1:
            raise ValueError("Unsupported icon catalog")
        rows = document.get("stickers")
        assignments = document.get("assignments")
        verified_ids = document.get("verified_ids", [])
        if not isinstance(rows, list) or not isinstance(assignments, dict) or not isinstance(verified_ids, list):
            raise ValueError("Invalid icon catalog")
        stickers = {}
        for row in rows:
            custom_id, emoji = row.get("custom_emoji_id"), row.get("emoji")
            if (row.get("type") == "custom_emoji" and isinstance(custom_id, str) and DIGITS.fullmatch(custom_id)
                    and isinstance(emoji, str) and 0 < len(emoji) <= 32 and not any(c in emoji for c in "<>&\n\r")):
                stickers[custom_id] = row
        result = {}
        for semantic, custom_id in assignments.items():
            key = semantic.lower()
            if key not in FALLBACK or key in result or not isinstance(custom_id, str) or custom_id not in stickers or custom_id not in verified_ids:
                raise ValueError("Icon map contains an unverified identifier")
            row = stickers[custom_id]
            result[key] = Icon(key, FALLBACK[key], custom_id, row["emoji"], PACK, True,
                               row.get("needs_repainting") is True)
        return cls(result)


class IconDispatch:
    """Единый преобразователь пользовательских сообщений и кнопок."""

    def __init__(self, registry=None, *, mode="AUTO", now=time.monotonic):
        self.registry = registry or EmojiRegistry()
        self.available = any(v.checked for v in self.registry.entries.values())
        self.mode = mode if mode in MODES else "STANDARD"
        self.now = now
        self.disabled_until = 0.0

    @classmethod
    def configured(cls):
        mode = os.environ.get("JOURNAL_ICON_MODE", "AUTO").upper()
        path = os.environ.get("JOURNAL_ICON_CATALOG", Path(__file__).with_name("ios_icons.json"))
        if not path:
            return cls(mode=mode)
        try:
            with Path(path).open("rb") as stream:
                document = json.loads(stream.read(256 * 1024 + 1))
            return cls(EmojiRegistry.from_catalog(document), mode=mode)
        except (OSError, ValueError, TypeError, AttributeError):
            return cls(mode="STANDARD")

    @staticmethod
    def tag(icon):
        return f'<tg-emoji emoji-id="{icon.custom_id}">{escape(icon.sticker_emoji)}</tg-emoji>'

    def _decorate_lines(self, text):
        if "\n" not in text and "\r" not in text:
            lines = [text]
        else:
            lines = text.splitlines(keepends=True)
        protected = 0
        result = []
        changed = 0
        for raw in lines:
            newline = ""
            line = raw
            if raw.endswith("\r\n"):
                line, newline = raw[:-2], "\r\n"
            elif raw.endswith("\n") or raw.endswith("\r"):
                line, newline = raw[:-1], raw[-1]
            updated = line
            if protected == 0:
                # Иконка может стоять в начале строки, сразу после <b>/<strong>
                # или перед <b> в служебной строке. Внутри blockquote/code/pre/a
                # пользовательский текст не переписывается.
                match = re.match(r"^(?P<indent>[ \t]*)(?P<bullet>[•·][ \t]+)?(?P<bold><(?:b|strong)>)?(?P<glyph>"
                                 + "|".join(re.escape(g) for g in _EDGE_GLYPHS) + r")(?=\s|</?(?:b|strong)>|$)",
                                 line)
                if match:
                    key = glyph_key(match.group("glyph"))
                    icon = self.registry.custom(key) if key else None
                    if icon:
                        updated = (match.group("indent") + (match.group("bold") or "")
                                   + self.tag(icon) + line[match.end():])
                        changed += 1
            for tag in _PROTECTED_RE.finditer(line):
                if tag.group(1):
                    protected = max(0, protected - 1)
                else:
                    protected += 1
            result.append(updated + newline)
        return "".join(result), changed

    def _starts_with_icon(self, text):
        return bool(re.match(r"^[ \t]*(?:<(?:b|strong)>)?[ \t]*<tg-emoji\b", text))

    def _compose_text(self, text, semantic, html):
        if not isinstance(text, str) or not text:
            return text, False

        body = text if html else escape(text)
        body, changed = self._decorate_lines(body)
        if semantic:
            icon = self.registry.custom(semantic)
            if icon and not self._starts_with_icon(body):
                # Старый Unicode-префикс не должен остаться рядом с custom.
                strip = _EDGE_RE.match(body)
                if strip and strip.start() == 0:
                    prefix_key = glyph_key(strip.group(0))
                    if prefix_key and self.registry.custom(prefix_key):
                        body = body[strip.end():].lstrip(" \t")
                body = self.tag(icon) + " " + body
                changed = True
        # Если изменений нет, исходный plain/HTML payload не трогаем.
        if not changed:
            return text, False
        return body, True

    def _compose_button(self, keyboard_type, button, action):
        if not isinstance(button, dict) or not isinstance(button.get("text"), str):
            return None
        raw = button["text"]
        if not raw:
            return None
        label = raw
        marker = None
        stripped_lead = label.lstrip(" \t")
        for symbol, key in (("✓", "check"), ("○", "empty"), ("★", "favorite")):
            if stripped_lead.startswith(symbol):
                marker = key
                break
        key = action_icon(action)
        if marker in ("check", "empty"):
            key = marker
        if keyboard_type == "keyboard":
            key = key or PLATFORM_BUTTONS.get(raw)
        trailing_key = None
        if key is None and marker is None:
            # Для служебных кнопок без известного действия допускаем иконку
            # только по явному крайнему служебному эмодзи. Динамические
            # подписи (например, имя чата) не переписываются.
            lead = _leading_glyph(raw)
            lead_key = glyph_key(lead) if lead else None
            if lead_key in ("back", "forward", "expand", "collapse"):
                key = lead_key
            match = re.search(r"([↑↓←→])\s*$", raw)
            if match:
                trailing_key = glyph_key(match.group(1))
        if key is None and marker is not None:
            key = marker
        if key is None and trailing_key in ("back", "forward", "expand", "collapse"):
            key = trailing_key
        if key is None and action and action.split(".", 1)[0] in ("default", "project"):
            # Настройки: маркер ✓/○ уже определяет состояние.
            key = marker
        if key is None and action and action.startswith("project."):
            key = marker
        if key is None:
            # Кнопки без callback (URL/обычные) получают иконку только при
            # явном служебном маркере в начале.
            if marker is None:
                return None
            key = marker
        if key is None:
            return None
        icon = self.registry.custom(key)
        if not icon:
            return None
        cleaned = raw
        # Селекторные маркеры и служебные эмодзи с краёв заменяются иконкой.
        if marker is not None:
            cleaned = re.sub(r"^[ \t]*[✓○★]\ufe0f?[ \t]*", "", cleaned, count=1)
        cleaned = _strip_edges(cleaned)
        if not cleaned:
            cleaned = raw
        if cleaned == raw and button.get("icon_custom_emoji_id") == icon.custom_id:
            return None
        return dict(button, text=cleaned, icon_custom_emoji_id=icon.custom_id)

    def compose(self, params, semantic=None):
        if params.get("business_connection_id"):
            return params
        if not self.available or self.mode == "STANDARD" or self.disabled_until > self.now():
            return params
        output = params
        for field in ("text", "caption"):
            if isinstance(params.get(field), str):
                key = "entities" if field=="text" else "caption_entities"
                entities=params.get(key)
                limit=4096 if field=="text" else 1024
                size=len(params[field].encode("utf-16-le"))//2
                if entities:
                    # Форматированный пост. Текст и исходные диапазоны не переформатируем.
                    icon=self.registry.custom(semantic)
                    if (icon and semantic in ("broadcast","update") and len(entities)<100
                            and not params.get("parse_mode") and not _leading_glyph(params[field])
                            and not any(e.get("offset")==0 and e.get("type")=="custom_emoji" for e in entities)):
                        prefix=icon.sticker_emoji+" "
                        shift=len(prefix.encode("utf-16-le"))//2
                        if size+shift<=limit:
                            first=dict(type="custom_emoji",offset=0,length=shift-1,custom_emoji_id=icon.custom_id)
                            adjusted=[dict(e,offset=e["offset"]+shift) for e in entities]
                            output=dict(output,**{field:prefix+params[field], key:[first,*adjusted]})
                    continue
                if size>limit-12:
                    continue
                mode = params.get("parse_mode")
                if mode not in (None, "HTML"):
                    continue
                body, changed = self._compose_text(params[field], semantic if field == "text" else None,
                                                   mode == "HTML")
                if changed:
                    output = dict(output, parse_mode="HTML", **{field: body})
        markup = params.get("reply_markup")
        keyboard_type = next((field for field in ("inline_keyboard", "keyboard")
                              if isinstance(markup, dict) and isinstance(markup.get(field), list)), None)
        if keyboard_type:
            converted = None
            for i, row in enumerate(markup[keyboard_type]):
                if not isinstance(row, list):
                    continue
                for j, button in enumerate(row):
                    if not isinstance(button, dict):
                        continue
                    action = callback_action(button.get("callback_data"))
                    new_button = self._compose_button(keyboard_type, button, action)
                    if new_button is None:
                        continue
                    if converted is None:
                        converted = deepcopy(markup)
                    converted[keyboard_type][i][j] = new_button
            if converted is not None:
                output = dict(output, reply_markup=converted)
        return output

    async def send(self, call, error_type, method, params, upload, still_valid, semantic=None):
        rich = self.compose(params, semantic) if method in (
            "sendMessage", "editMessageText", "sendPhoto", "sendDocument", "sendAudio", "sendVideo", "sendVoice", "sendAnimation", "editMessageCaption", "editMessageReplyMarkup") else params
        attachment = {"_upload": upload} if upload is not None else {}
        try:
            return await call(method, **attachment, **rich)
        except error_type as error:
            if rich is params or error.code != 400 or error.category != "custom_emoji_rejected":
                raise
            self.disabled_until = self.now() + 6 * 3600
            if not await still_valid():
                raise
            return await call(method, **attachment, **params)


def payload_icon(params, raw):
    if '_story_epoch' in raw:
        return 'statistics'
    if params.get('entities') or params.get('business_connection_id'):
        return None
    line = str(params.get('text', '')).removeprefix('<b>').split('\n', 1)[0].lower()
    for prefix, key in (('добро пожаловать', 'home'), ('telegram journal', 'journal'), ('голосовое', 'audio'),
                        ('задач', 'tasks'), ('поручение', 'tasks'), ('не удалось', 'error'), ('ошибка', 'error'),
                        ('готово', 'success'), ('сохранено', 'success'), ('напоминание', 'reminders'),
                        ('обновление', 'update'), ('рассылка', 'broadcast'), ('story insights', 'statistics'),
                        ('настройки', 'settings'), ('файлы', 'files'), ('память', 'memory'),
                        ('архив', 'archive')):
        if line.startswith(prefix):
            return key
    stripped = line.lstrip()
    match = _EDGE_RE.match(stripped)
    if match:
        return glyph_key(match.group(0))
    return None
