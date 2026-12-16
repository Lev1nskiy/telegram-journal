"""BC-EMOJI 2.5.5.2: сохранение Custom Emoji и сущностей в Broadcast Manager."""
import copy
import unittest

from journal_broadcast import BroadcastManager, payload_from, preserve_entities
from qa import test_broadcast_247 as fixtures


CUSTOM_ID = "5368324170671202286"
CUSTOM_ID_2 = "5368324170671202287"


def custom_message(text="Обновление 😀 готово", offset=11):
    return {"text": text, "entities": [
        {"type": "bold", "offset": 0, "length": 10},
        {"type": "custom_emoji", "offset": offset, "length": 2, "custom_emoji_id": CUSTOM_ID},
        {"type": "text_link", "offset": 14, "length": 6, "url": "https://example.org"},
    ]}


class BroadcastEmoji2552(unittest.IsolatedAsyncioTestCase):
    def fixture(self, count=1):
        helper = fixtures.CampaignTest()
        self.addCleanup(helper.doCleanups)
        return helper.fixture(count)

    async def test_bc_emoji_01_02_03_05_06_payload_and_serialization(self):
        message = custom_message()
        method, payload = payload_from(message)
        self.assertEqual(method, "sendMessage")
        self.assertEqual(payload["text"], message["text"])
        self.assertEqual(payload["entities"], message["entities"])
        self.assertEqual(payload["entities"][1]["custom_emoji_id"], CUSTOM_ID)
        manager, _, _, _ = self.fixture()
        campaign = manager.create(99)
        manager.content(99, campaign["id"], message)
        stored = manager.get(99, campaign["id"])
        self.assertEqual(stored["payload"]["entities"], message["entities"])
        restored = BroadcastManager(manager.runtime, {99})
        self.assertEqual(restored.get(99, campaign["id"])["payload"]["entities"], message["entities"])

    async def test_bc_emoji_04_caption_entities_preserved(self):
        message = {
            "photo": [{"file_id": "photo-1"}],
            "caption": "Фото 😀",
            "caption_entities": [
                {"type": "bold", "offset": 0, "length": 4},
                {"type": "custom_emoji", "offset": 5, "length": 2, "custom_emoji_id": CUSTOM_ID},
            ],
        }
        method, payload = payload_from(message)
        self.assertEqual(method, "sendPhoto")
        self.assertEqual(payload["photo"], "photo-1")
        self.assertEqual(payload["caption"], "Фото 😀")
        self.assertEqual(payload["caption_entities"], message["caption_entities"])
        manager, _, calls, _ = self.fixture()
        campaign = manager.create(99)
        manager.content(99, campaign["id"], message)
        calls.clear()
        await manager.preview(99, campaign["id"])
        preview = [c for c in calls if c[0] == "preview:sendPhoto"][-1][1]
        self.assertEqual(preview["caption_entities"], message["caption_entities"])

    async def test_bc_emoji_07_08_09_10_11_12_13_14_21_22_23_preview_edits_and_send(self):
        manager, _, calls, _ = self.fixture()
        campaign = manager.create(99)
        ident = campaign["id"]
        # Первая редакция: Unicode-эмодзи заменён на Custom Emoji.
        first = {"text": "Обновление 😀 готово", "entities": [
            {"type": "custom_emoji", "offset": 11, "length": 2, "custom_emoji_id": CUSTOM_ID},
        ]}
        manager.content(99, ident, first)
        calls.clear()
        await manager.preview(99, ident)
        preview = [c[1] for c in calls if c[0] == "preview:sendMessage" and "Предпросмотр" not in c[1].get("text", "")][-1]
        self.assertIsNone(preview.get("_journal_icon"))
        self.assertEqual(preview["entities"], first["entities"])
        # Вторая редакция: заменён идентификатор одного Custom Emoji и добавлен жирный/ссылка.
        second = {"text": "Обновление 😀 готово", "entities": [
            {"type": "bold", "offset": 0, "length": 10},
            {"type": "custom_emoji", "offset": 11, "length": 2, "custom_emoji_id": CUSTOM_ID_2},
            {"type": "text_link", "offset": 14, "length": 6, "url": "https://example.org"},
        ]}
        calls.clear()
        manager.content(99, ident, second)
        await manager.preview(99, ident)
        preview = [c[1] for c in calls if c[0] == "preview:sendMessage" and "Предпросмотр" not in c[1].get("text", "")][-1]
        self.assertEqual(preview["entities"], second["entities"])
        self.assertNotIn(CUSTOM_ID, str(preview["entities"]))
        # Третья редакция: эмодзи удалён — автоматически не возвращается.
        third = {"text": "Обновление готово", "entities": [
            {"type": "bold", "offset": 0, "length": 10},
        ]}
        calls.clear()
        manager.content(99, ident, third)
        await manager.preview(99, ident)
        current = manager.get(99, ident)
        self.assertNotIn("custom_emoji", str(current["payload"]["entities"]))
        await manager.confirm(99, ident, current["revision"])
        calls.clear()
        await manager.step()
        sent = [c for c in calls if c[0] == "sendMessage"]
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0][1]["entities"], third["entities"])
        self.assertNotIn("custom_emoji", str(sent[0][1]["entities"]))

    async def test_bc_emoji_15_16_17_18_19_20_entities_utf16_and_multiline(self):
        # Смешанные сущности: кириллица, эмодзи вне BMP, многострочность, ссылка, цитата.
        raw = "Привет 😀\nстрока ещё 😀"
        entities = [
            {"type": "bold", "offset": 0, "length": 6},
            {"type": "custom_emoji", "offset": 7, "length": 2, "custom_emoji_id": CUSTOM_ID},
            {"type": "blockquote", "offset": 10, "length": 10},
            {"type": "text_link", "offset": 10, "length": 10, "url": "https://example.org/a?b=1"},
            {"type": "custom_emoji", "offset": 21, "length": 2, "custom_emoji_id": CUSTOM_ID_2},
        ]
        message = {"text": raw, "entities": entities}
        method, payload = payload_from(message)
        self.assertEqual(method, "sendMessage")
        self.assertEqual(payload["entities"], entities)
        # Повреждённые координаты отбрасываются, корректные сохраняются.
        broken = copy.deepcopy(entities) + [
            {"type": "bold", "offset": 999, "length": 2},
            {"type": "custom_emoji", "offset": 0, "length": 2, "custom_emoji_id": "not-a-number"},
            {"type": "unknown", "offset": 0, "length": 1},
        ]
        clean = preserve_entities(broken, raw)
        self.assertEqual(clean, entities)
        manager, _, calls, _ = self.fixture()
        campaign = manager.create(99)
        manager.content(99, campaign["id"], message)
        calls.clear()
        await manager.preview(99, campaign["id"])
        preview = [c[1] for c in calls if c[0] == "preview:sendMessage" and "Предпросмотр" not in c[1].get("text", "")][-1]
        self.assertEqual(preview["entities"], entities)
        self.assertIn("\n", preview["text"])

    async def test_bc_emoji_11_intentionally_kept_unicode_not_replaced(self):
        message = {"text": "Обновление 😀 готово"}
        method, payload = payload_from(message)
        self.assertEqual(payload, {"text": message["text"]})
        self.assertNotIn("entities", payload)
        manager, _, calls, _ = self.fixture()
        campaign = manager.create(99)
        manager.content(99, campaign["id"], message)
        stored = manager.get(99, campaign["id"])
        self.assertEqual(stored["payload"]["text"], message["text"])
        self.assertNotIn("entities", stored["payload"])

    async def test_bc_emoji_24_25_27_error_keeps_draft_and_entities(self):
        manager, _, calls, errors = self.fixture()
        campaign = manager.create(99)
        message = custom_message()
        manager.content(99, campaign["id"], message)
        await manager.preview(99, campaign["id"])
        current = manager.get(99, campaign["id"])
        await manager.confirm(99, campaign["id"], current["revision"])
        calls.clear()
        # Имитируем отказ Telegram на Custom Emoji.
        class Reject(Exception):
            code = 400
            category = "custom_emoji_rejected"
        errors.append(Reject())
        # Runtime bot ApiError используется в шаге; подменяем тип ошибки в фикстуре.
        import bot_22_experimental as bot
        original = errors[0]
        errors[0] = bot.ApiError(400, category="custom_emoji_rejected")
        await manager.step()
        sent = [c for c in calls if c[0] == "sendMessage"]
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0][1]["entities"], message["entities"])
        draft = manager.get(99, campaign["id"])
        self.assertEqual(draft["payload"]["entities"], message["entities"])
        self.assertEqual(draft["payload"]["text"], message["text"])
        stats = manager.stats(99, campaign["id"])
        self.assertEqual(stats["counts"].get("FAILED"), 1)
        self.assertIn("custom_emoji_rejected", stats["errors"])

    async def test_bc_emoji_21_preview_and_send_payload_match_after_restart(self):
        manager, _, calls, _ = self.fixture()
        campaign = manager.create(99)
        message = custom_message()
        calls.clear()
        manager.content(99, campaign["id"], message)
        await manager.preview(99, campaign["id"])
        content_preview = [c[1] for c in calls if c[0] == "preview:sendMessage"
                            and "Предпросмотр" not in c[1].get("text", "")][-1]
        preview = {k: v for k, v in content_preview.items()
                   if k not in ("chat_id", "_journal_icon")}
        current = manager.get(99, campaign["id"])
        await manager.confirm(99, campaign["id"], current["revision"])
        calls.clear()
        await manager.step()
        sent = [c for c in calls if c[0] == "sendMessage"][-1][1]
        sent = {k: v for k, v in sent.items() if k != "chat_id"}
        self.assertEqual(sent, preview)
        self.assertEqual(sent["entities"], message["entities"])

    async def test_bc_emoji_28_29_admin_restrictions_still_enforced(self):
        manager, _, calls, _ = self.fixture()
        campaign = manager.create(99)
        with self.assertRaises(PermissionError):
            manager.content(1, campaign["id"], {"text": "x"})
        with self.assertRaises(PermissionError):
            await manager.preview(1, campaign["id"])
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
