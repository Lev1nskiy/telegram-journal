"""Служебные иконки интерфейса из проверяемого каталога tgiosicons."""
from copy import deepcopy
from dataclasses import dataclass
from html import escape
import json
import os
from pathlib import Path
import re
import time
from types import MappingProxyType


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
DIGITS = re.compile(r"[1-9][0-9]{0,19}", re.ASCII)
SERVICE_HEADINGS = {
    "Story Insights":"statistics", "Голосовое":"audio", "Память":"memory", "Ошибка":"error",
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
BUTTON_ACTIONS = {
    "pick":"search","open":"source","stop":"warning","preview":"info","digest":"morning","voice":"audio","detail.transcript":"audio","detail.message":"audio","view":"tasks","brief":"morning","nav.search":"search","detail.prev":"back","detail.next":"forward","context":"contacts",
    "chats": "contacts", "directory.input": "search", "directory.favorite": "favorite",
    "directory.recent": "recent", "period": "calendar", "filters": "filter",
    "mode.hybrid": "deep_search", "mode.semantic": "memory", "mode.exact": "exact",
    "search_settings": "settings", "nav.files": "file", "nav.tasks": "tasks",
    "nav.settings": "settings", "detail.source": "source", "detail.context": "contacts",
    "results": "back", "history": "history", "brief.open": "morning",
    "nav.scoped": "search", "nav.source": "source", "nav.related": "contacts",
    "next": "forward", "prev": "back", "back": "back", "reset": "refresh",
    "download": "download", "toggle": "expand", "confirm": "check", "done": "check",
    "cancel": "back", "due": "calendar", "snooze": "clock", "correct": "success",
    "false_positive": "warning", "nav.file_chat": "contacts",
}
CALLBACK = re.compile(r"(?:ds|ju|jb):[0-9a-f]{12}:[0-9]{1,8}:([a-z0-9_.-]{1,39})")
PLATFORM_BUTTONS = {"Мои чаты":"contacts", "Выбрать диалог":"contacts", "Родные настройки Telegram":"settings"}
CARD_ICONS = {"digest":"morning","home":"home","edit":"edit","deleted":"delete","task":"tasks","tasks":"tasks",
              "settings":"settings","results":"search","briefing":"morning","prompt":"info"}
PLAIN_ICONS = (
    (("ошибка", "не удалось", "Telegram отклонил"),"error"),
    (("не подключено", "недоступно", "проверь"),"warning"),
    (("запрошен экспорт", "экспорт"),"export"),
    (("готово", "сохранено"),"success"),
    (("архив","обнаруженные диалоги"),"archive"),
    (("файлы",), "files"),
    (("voice","голосовое"), "audio"),
    (("Story Insights",),"statistics"), (("обновление",),"update"), (("напоминание",),"reminders"), (("задача",),"tasks"),
    (("журнал","journal"),"journal"),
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
    return FALLBACK[key]


def heading(key, label):
    return "<b>" + escape(glyph(key) + " " + label) + "</b>"


def service_label(key, label):
    return glyph(key) + " " + label


def service_icon(text):
    start=text.casefold()
    for prefixes,key in PLAIN_ICONS:
        if start.startswith(tuple(v.casefold() for v in prefixes)):
            return key
    return "info"


class EmojiRegistry:
    def __init__(self, custom=None):
        self.entries = MappingProxyType({name.upper(): (custom or {}).get(name, Icon(name, value))
                                         for name, value in FALLBACK.items()})

    def custom(self, key):
        entry = self.entries.get(key.upper()) if isinstance(key, str) else None
        return entry if entry and entry.checked else None

    @classmethod
    def from_catalog(cls, document):
        if document.get("source") != PACK or document.get("format") != 1:
            raise ValueError("Unsupported icon catalog")
        rows = document.get("stickers")
        assignments = document.get("assignments")
        verified_ids = document.get("verified_ids", [])
        if not isinstance(rows, list) or not isinstance(assignments, dict) or not isinstance(verified_ids,list):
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
            if key not in FALLBACK or key in result or not isinstance(custom_id,str) or custom_id not in stickers or custom_id not in verified_ids:
                raise ValueError("Icon map contains an unverified identifier")
            row = stickers[custom_id]
            result[key] = Icon(key, FALLBACK[key], custom_id, row["emoji"], PACK, True,
                               row.get("needs_repainting") is True)
        return cls(result)


class IconDispatch:
    """Проба на штатном сообщении. Явный отказ Telegram отключает декор до истечения TTL."""

    def __init__(self, registry=None, *, mode="AUTO", now=time.monotonic):
        self.registry = registry or EmojiRegistry()
        self.available = any(v.checked for v in self.registry.entries.values())
        self.mode = mode if mode in MODES else "STANDARD"
        self.now = now
        self.disabled_until = 0.0

    @classmethod
    def configured(cls):
        mode = os.environ.get("JOURNAL_ICON_MODE", "AUTO").upper()
        path = os.environ.get("JOURNAL_ICON_CATALOG",Path(__file__).with_name("ios_icons.json"))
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

    def compose(self, params, semantic=None):
        if len(str(params.get("text","")).encode("utf-16-le"))>8100:return params
        if params.get("business_connection_id"):return params
        if not self.available or self.mode == "STANDARD" or self.disabled_until > self.now():
            return params
        output = params
        text = params.get("text")
        if isinstance(text, str) and params.get("parse_mode") == "HTML" and not params.get("entities"):
            for label, key in SERVICE_HEADINGS.items():
                icon = self.registry.custom(key)
                prefix = heading(key, label)
                if icon and text.startswith(prefix):
                    encoded = f'<b>{self.tag(icon)} {escape(label)}</b>'
                    output = dict(output, text=encoded + text[len(prefix):])
                    break
        if output is params and isinstance(text, str) and text and not params.get("entities"):
            icon = self.registry.custom(semantic)
            mode = params.get("parse_mode")
            if icon and mode in (None, "HTML"):
                if text.startswith('⏰ Напоминание') and self.registry.custom('reminders'):
                    icon=self.registry.custom('reminders')
                    text=text[2:]
                elif text.startswith('📌 ') and semantic=='tasks':
                    text=text[2:]
                prefix = icon.fallback + " "
                text = text[len(prefix):] if text.startswith(prefix) else text
                if text.startswith("<b>"+prefix) and mode=="HTML":
                    output = dict(output, text="<b>"+self.tag(icon)+" "+text[len(prefix)+3:])
                    text = None
                body = escape(text) if mode is None else text
                if body is not None:
                    output = dict(output, parse_mode="HTML", text=self.tag(icon) + " " + body)
        markup = params.get("reply_markup")
        keyboard_type = next((field for field in ("inline_keyboard","keyboard")
                              if isinstance(markup,dict) and isinstance(markup.get(field),list)),None)
        if keyboard_type:
            converted = None
            for i, row in enumerate(markup[keyboard_type]):
                for j, button in enumerate(row):
                    if not isinstance(button,dict):continue
                    data = button.get("callback_data")
                    match = CALLBACK.fullmatch(data) if isinstance(data, str) else None
                    action = match[1] if match else ""
                    key = BUTTON_ACTIONS.get(action) or BUTTON_ACTIONS.get(action.split(".",1)[0])
                    if keyboard_type=="keyboard" and button.get("request_chat"):
                        key=PLATFORM_BUTTONS.get(button.get("text"),"contacts")
                    icon = self.registry.custom(key)
                    if not icon:
                        continue
                    if keyboard_type=="keyboard" and not button.get("request_chat"):
                        continue
                    if converted is None:
                        converted = deepcopy(markup)
                    new = converted[keyboard_type][i][j]
                    label = new["text"]
                    prefix = icon.fallback + " "
                    if keyboard_type=="inline_keyboard":
                        clean=re.sub(r'^(?:📋|📌|🔴|⚙️|🔗|💬|⬆️|⬇️|→|←|🔎|🔍|📁|🧠|⏰|🔔) +','',label)
                        new["text"] = (label[len(prefix):] if label.startswith(prefix) else clean) or label
                    new["icon_custom_emoji_id"] = icon.custom_id
            if converted is not None:
                output = dict(output, reply_markup=converted)
        return output

    async def send(self, call, error_type, method, params, upload, still_valid, semantic=None):
        rich = self.compose(params,semantic) if method in ("sendMessage","editMessageText") else params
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


def payload_icon(params,raw):
    if '_story_epoch' in raw:return 'statistics'
    if params.get('entities') or params.get('business_connection_id'):return None
    line=str(params.get('text','')).removeprefix('<b>').split('\n',1)[0].lower()
    for prefix,key in (('добро пожаловать','home'),('telegram journal','journal'),('голосовое','audio'),
                       ('задач','tasks'),('поручение','tasks'),('не удалось','error'),('ошибка','error'),
                       ('готово','success'),('сохранено','success'),('напоминание','reminders'),
                       ('обновление','update'),('рассылка','broadcast'),('story insights','statistics'),
                       ('настройки','settings'),('файлы','files'),('память','memory'),('архив','archive')):
        if line.startswith(prefix):return key
    return None
