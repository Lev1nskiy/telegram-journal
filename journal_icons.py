"""Штатные Unicode-иконки интерфейса."""
from html import escape
from types import MappingProxyType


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

def glyph(key):
    return FALLBACK[key]


def heading(key, label):
    return "<b>" + escape(glyph(key) + " " + label) + "</b>"


def service_label(key, label):
    return glyph(key) + " " + label
