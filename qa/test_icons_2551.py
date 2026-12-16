"""Регрессии Custom Emoji: отсутствие дублей Custom + Unicode и единый реестр."""
import unittest

from journal_icons import IconDispatch, heading, payload_icon, service_icon, FALLBACK


class FakeApiError(Exception):
    def __init__(self, code, category="api"):
        super().__init__(category)
        self.code = code
        self.category = category


def catalog():
    rows = [
        ("10001", "🔍", "SEARCH"), ("10002", "💬", "CONTACTS"),
        ("10003", "🎛", "FILTER"), ("10004", "📅", "CALENDAR"),
        ("10005", "⚙", "SETTINGS"), ("10006", "☀️", "MORNING"),
        ("10007", "⬅️", "BACK"), ("10008", "✏️", "EDIT"), ("10009", "🗂", "TASKS"),
        ("10010", "✅", "CHECK"), ("10011", "⭐️", "FAVORITE"),
        ("10012", "❗️", "WARNING"), ("10013", "✅", "SUCCESS"), ("10014", "⚪️", "EMPTY"),
    ]
    return dict(format=1, source="tgiosicons",
                stickers=[dict(type="custom_emoji", custom_emoji_id=i, emoji=e) for i, e, _ in rows],
                assignments={key: i for i, e, key in rows}, verified_ids=[i for i, e, key in rows])


class Icons2551(unittest.TestCase):
    def setUp(self):
        self.dispatch = IconDispatch(IconDispatch.configured().registry)
        self.assertTrue(self.dispatch.available)

    def test_catalog_has_no_duplicate_or_unknown_identifiers(self):
        from journal_icons import EmojiRegistry
        with open("ios_icons.json", "rb") as f:
            import json
            registry = EmojiRegistry.from_catalog(json.load(f))
        self.assertEqual(len(registry.entries), 48)
        ids = {v.custom_id for v in registry.entries.values() if v.checked}
        self.assertTrue(ids)

    def test_line_icons_replace_unicode_without_touching_blockquotes_or_prose(self):
        text = (heading("search", "Deep Search") + "\n"
                "Текст Telegram → Устройства\n"
                "<b>📋 Мои задачи</b>\n"
                "• 🔔 Задача\n"
                "<blockquote>🔎 пользовательский текст</blockquote>\n"
                "⚠️ <b>Ошибка</b>")
        out = self.dispatch.compose(dict(chat_id=1, text=text, parse_mode="HTML"))
        self.assertEqual(out["parse_mode"], "HTML")
        lines = out["text"].splitlines()
        self.assertIn("tg-emoji", lines[0])
        self.assertEqual(lines[1], "Текст Telegram → Устройства")
        self.assertIn("tg-emoji", lines[2])
        self.assertIn("tg-emoji", lines[3])
        import re
        visible = re.sub(r'<tg-emoji emoji-id="[0-9]+">[^<]*</tg-emoji>', "", "\n".join(lines))
        self.assertNotIn("🔔", visible)
        self.assertNotIn("📋", visible)
        self.assertNotIn("⚠️", visible)
        self.assertEqual(lines[4], "<blockquote>🔎 пользовательский текст</blockquote>")
        self.assertIn("tg-emoji", lines[5])
        self.assertNotIn("⚠️", lines[5])

    def test_buttons_strip_unicode_when_custom_icon_is_applied(self):
        payload = dict(chat_id=1, text="Привет", parse_mode="HTML", reply_markup={"inline_keyboard": [[
            {"text": "📎 Тип и фильтры", "callback_data": "ds:123456789abc:4:filters"},
            {"text": "☀️ Утренняя сводка", "callback_data": "ju:123456789abc:4:brief.open"},
            {"text": "← Назад", "callback_data": "ju:123456789abc:4:back"},
            {"text": "✓ Подробно", "callback_data": "ju:123456789abc:4:default.detailed"},
            {"text": "Избранное ★", "callback_data": "ds:123456789abc:4:directory.star"},
            {"text": "📎 Выбрать", "callback_data": "ds:123456789abc:4:type.photo"},
            {"text": "💬 Имя", "callback_data": "ds:123456789abc:4:chat.0"},
            {"text": "Обычная", "callback_data": "ju:123456789abc:4:status"},
        ]]})
        out = self.dispatch.compose(payload)
        buttons = out["reply_markup"]["inline_keyboard"][0]
        for button in buttons:
            if "icon_custom_emoji_id" in button:
                self.assertFalse(any(ord(c) > 0x2000 for c in button["text"]), button)
        texts = [b["text"] for b in buttons]
        self.assertEqual(texts[:4], ["Тип и фильтры", "Утренняя сводка", "Назад", "Подробно"])
        self.assertEqual(texts[4], "Избранное")
        self.assertEqual(texts[5], "Выбрать")
        self.assertEqual(texts[6], "💬 Имя")
        self.assertNotIn("icon_custom_emoji_id", buttons[6])
        self.assertEqual(buttons[0]["icon_custom_emoji_id"], self.dispatch.registry.custom("filter").custom_id)
        self.assertEqual(buttons[3]["icon_custom_emoji_id"], self.dispatch.registry.custom("check").custom_id)

    def test_priority_and_dropped_button_glyphs(self):
        out = self.dispatch.compose(dict(chat_id=1, text="<b>🔴 Просроченные</b>\n🟡 Обычная\n🟢 Готово", parse_mode="HTML"))
        self.assertEqual(out["text"].count("<tg-emoji"), 3)
        for glyph in ("🔴", "🟡", "🟢"):
            self.assertNotIn(glyph, out["text"])
        payload = dict(chat_id=1, text="x", parse_mode="HTML", reply_markup={"inline_keyboard": [[
            {"text": "⏸ Пауза", "callback_data": "jbc:11:0123456789ab:1:pause"},
            {"text": "▶️ Продолжить", "callback_data": "jbc:11:0123456789ab:1:resume"},
            {"text": "✖️ Отменить", "callback_data": "jbc:11:0123456789ab:1:cancel"},
        ]]})
        styled = self.dispatch.compose(payload)
        for button in styled["reply_markup"]["inline_keyboard"][0]:
            self.assertIn("icon_custom_emoji_id", button)
            self.assertFalse(any(ord(c) > 0x2000 for c in button["text"]), button)
            self.assertEqual(button["callback_data"].split(":")[-1] in ("pause", "resume", "cancel"), True)

    def test_plain_text_escape_and_semantic_fallback(self):
        payload = dict(chat_id=1, text="Значение <тест> и 🔍")
        out = self.dispatch.compose(payload, "search")
        self.assertEqual(out["parse_mode"], "HTML")
        self.assertTrue(out["text"].startswith('<tg-emoji emoji-id='))
        self.assertTrue(out["text"].endswith("Значение &lt;тест&gt; и 🔍"))
        self.assertEqual(self.dispatch.compose(payload, None), payload)

    def test_standard_mode_and_explicit_rejection_keep_unicode_fallback(self):
        payload = dict(chat_id=1, text="🔎 Найдено", parse_mode="HTML",
                       reply_markup={"inline_keyboard": [[{"text": "📎 Фильтр", "callback_data": "ds:123456789abc:4:filters"}]]})
        self.assertIs(IconDispatch(self.dispatch.registry, mode="STANDARD").compose(payload), payload)
        dispatch = IconDispatch(self.dispatch.registry)
        sent = []
        async def call(method, _upload=None, **params):
            sent.append(params)
            if len(sent) == 1:
                raise FakeApiError(400, "custom_emoji_rejected")
            return 1
        async def valid():
            return True
        import asyncio
        result = asyncio.run(dispatch.send(call, FakeApiError, "sendMessage", payload, None, valid))
        self.assertEqual(result, 1)
        self.assertEqual(sent[1], payload)
        self.assertEqual(sent[1]["text"], "🔎 Найдено")

    def test_service_icon_and_catalog_consistency(self):
        self.assertEqual(service_icon("🔎 Найдено"), "search")
        self.assertEqual(payload_icon({"text": "🔎 Найдено"}, {}), "search")
        self.assertTrue(all(v in FALLBACK for v in ("search", "filter", "settings")))

    def test_all_service_emoji_literals_are_audited(self):
        import pathlib
        import re
        from journal_icons import GLYPH_KEYS, _EDGE_RE
        root = pathlib.Path(__file__).resolve().parents[1]
        skip = {"qa", "tools", "docs", "nlp", "dist", "__pycache__", ".git"}
        pattern = re.compile(r"[\U0001F000-\U0001FAFF\u2190-\u21FF\u2300-\u23FF\u2600-\u27BF\u2B00-\u2BFF\u25A0-\u25FF\uFE0F\u200D\u20E3]+")
        uncovered = []
        for path in root.rglob("*.py"):
            if set(path.relative_to(root).parts) & skip or path.name == "journal_icons.py":
                continue
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                for match in pattern.finditer(line):
                    token = match.group(0)
                    if not any(ord(c) > 0x2000 for c in token) or token == "\ufe0f":
                        continue
                    if token not in GLYPH_KEYS and not _EDGE_RE.fullmatch(token):
                        uncovered.append((str(path.relative_to(root)), number, token))
        self.assertEqual(uncovered, [])

    def test_story_login_warning_buttons_and_qr_caption(self):
        from journal_icons import callback_action
        from story_bridge import LOGIN_PROMPT

        self.assertEqual(callback_action("sl:0123456789ab:connect"), "story.connect")
        self.assertEqual(callback_action("sl:0123456789ab:accept"), "story.connect")
        self.assertEqual(callback_action("sl:0123456789ab:cancel"), "story.cancel")
        self.assertEqual(callback_action("sl:0123456789ab:revoke"), "story.revoke")
        self.assertEqual(callback_action("sl:0123456789ab:policy"), "")
        revoke = self.dispatch.compose(dict(
            chat_id=1, text="Story Insights\n\nСтатус: подключён",
            reply_markup={"inline_keyboard": [[
                {"text": "Отключить Story Insights", "callback_data": "sl:0123456789ab:revoke"},
            ]]},
        ))
        revoke_button = revoke["reply_markup"]["inline_keyboard"][0][0]
        self.assertEqual(revoke_button["text"], "Отключить Story Insights")
        self.assertEqual(revoke_button["icon_custom_emoji_id"],
                         self.dispatch.registry.custom("warning").custom_id)
        rows = [
            [{"text": "Политика конфиденциальности", "callback_data": "sl:0123456789ab:policy"}],
            [{"text": "Согласие на обработку данных", "callback_data": "sl:0123456789ab:consent_doc"}],
            [{"text": "Даю согласие", "callback_data": "sl:0123456789ab:connect"},
             {"text": "Отмена", "callback_data": "sl:0123456789ab:cancel"}],
        ]
        payload = dict(chat_id=1, text=LOGIN_PROMPT, reply_markup={"inline_keyboard": rows})
        styled = self.dispatch.compose(payload, "statistics")
        self.assertIn("<tg-emoji", styled["text"])
        self.assertIn("Story Insights", styled["text"])
        labels = [b["text"] for row in styled["reply_markup"]["inline_keyboard"] for b in row]
        self.assertEqual(labels, ["Политика конфиденциальности", "Согласие на обработку данных",
                                  "Даю согласие", "Отмена"])
        styled_rows = styled["reply_markup"]["inline_keyboard"]
        self.assertEqual(styled_rows[2][0]["icon_custom_emoji_id"],
                         self.dispatch.registry.custom("check").custom_id)
        self.assertEqual(styled_rows[2][1]["icon_custom_emoji_id"],
                         self.dispatch.registry.custom("back").custom_id)
        raw = IconDispatch(self.dispatch.registry, mode="STANDARD").compose(payload)
        self.assertIs(raw, payload)
        self.assertEqual([b["text"] for row in raw["reply_markup"]["inline_keyboard"] for b in row],
                         ["Политика конфиденциальности", "Согласие на обработку данных",
                          "Даю согласие", "Отмена"])
        qr = dict(
            chat_id=1, protect_content=True, caption="Отсканируйте QR-код в Telegram.\n\nИнструкция",
            reply_markup={"inline_keyboard": [[
                {"text": "Отмена", "callback_data": "sl:0123456789ab:cancel"},
            ]]},
        )
        rich = self.dispatch.compose(qr)
        self.assertEqual(rich["caption"], qr["caption"])
        self.assertEqual(rich["reply_markup"]["inline_keyboard"][0][0]["text"], "Отмена")
        self.assertEqual(
            rich["reply_markup"]["inline_keyboard"][0][0]["icon_custom_emoji_id"],
            self.dispatch.registry.custom("back").custom_id,
        )
        cancelled = self.dispatch.compose(dict(
            chat_id=1, message_id=2, caption="Подключение отменено.",
            reply_markup={"inline_keyboard": []},
        ))
        self.assertEqual(cancelled["caption"], "Подключение отменено.")

    def test_broadcast_keyboards_never_duplicate_custom_and_unicode(self):
        from broadcast_admin import campaign_keyboard, menu_button
        campaign = {"id": "0123456789ab", "revision": 1, "state": "DRAFT",
                    "payload": {"text": "Текст"}, "generated": True}
        rows = campaign_keyboard(None, campaign, 11)
        rows += [[menu_button(11, "➕ Создать", "create"), menu_button(11, "⚙️ Настройки", "settings")]]
        rows += [[menu_button(11, "⏸ Пауза", "pause"), menu_button(11, "✅ Подтвердить", "confirm")]]
        payload = {"chat_id": 11, "text": "Проверка", "parse_mode": "HTML",
                   "reply_markup": {"inline_keyboard": rows}}
        styled = self.dispatch.compose(payload)
        for row in styled["reply_markup"]["inline_keyboard"]:
            for button in row:
                if "icon_custom_emoji_id" in button:
                    self.assertFalse(any(ord(c) > 0x2000 for c in button["text"]), button)
                self.assertIn("callback_data", button)


if __name__ == "__main__":
    unittest.main()
