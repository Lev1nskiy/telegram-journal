"""Панель, ревизии, смена аудитории, пауза и безопасное возобновление."""
import time
import unittest

from broadcast_admin import campaign_button
from journal_broadcast import BroadcastManager
from qa import test_broadcast_247 as fixtures


class BroadcastAdminTest(unittest.IsolatedAsyncioTestCase):
    def fixture(self, count=2):
        helper = fixtures.CampaignTest()
        self.addCleanup(helper.doCleanups)
        return helper.fixture(count)

    async def campaign(self, manager):
        campaign = manager.create(99)
        manager.content(99, campaign["id"], {"text": "Тест"})
        await manager.preview(99, campaign["id"])
        return manager.get(99, campaign["id"])

    def private(self, owner, text):
        return {"message": {"chat": {"id": owner, "type": "private"}, "from": {"id": owner}, "text": text}}

    def callback(self, owner, data):
        return {"callback_query": {"id": "synthetic-query", "from": {"id": owner}, "data": data,
                "message": {"chat": {"id": owner, "type": "private"}, "from": {"id": 123, "is_bot": True}}}}

    async def test_main_panel_has_all_management_sections(self):
        manager, _, calls, _ = self.fixture()
        self.assertTrue(await manager.handle(self.private(99, "/broadcast")))
        self.assertEqual(manager.db.execute("SELECT count(*) FROM jb_campaigns").fetchone()[0], 0)
        buttons = calls[-1][1]["reply_markup"]["inline_keyboard"]
        self.assertEqual(len(buttons), 4)
        self.assertTrue(all(len(b["callback_data"].encode()) <= 64 for row in buttons for b in row))

    async def test_announcement_command_creates_complete_preview_without_manual_text(self):
        manager, _, calls, _ = self.fixture()
        from release_announcements import load_notes
        await manager.handle(self.private(99, '/announce_update '+load_notes()['version'].removesuffix(' RC')))
        ident = manager.db.execute("SELECT id FROM jb_campaigns").fetchone()[0]
        campaign = manager.get(99, ident)
        self.assertTrue(campaign["generated"])
        self.assertIn("Что нового", campaign["payload"]["text"])
        self.assertNotIn("успешно установлено", campaign["payload"]["text"])
        self.assertEqual(campaign["state"], "DRAFT")
        self.assertEqual(manager.db.execute("SELECT count(*) FROM jb_deliveries").fetchone()[0], 0)

    async def test_confirmation_rejects_changed_audience(self):
        manager, profiles, _, _ = self.fixture()
        campaign = await self.campaign(manager)
        profiles[2].store.put({"news": False}, "broadcast_preferences", 2)
        with self.assertRaisesRegex(ValueError, "Аудитория"):
            await manager.confirm(99, campaign["id"], campaign["revision"])
        await manager.preview(99, campaign["id"])
        await manager.confirm(99, campaign["id"], campaign["revision"])
        self.assertEqual(manager.stats(99, campaign["id"])["total"], 1)

    async def test_pause_survives_restart_and_resume_continues_remaining_only(self):
        manager, _, calls, _ = self.fixture(3)
        campaign = await self.campaign(manager)
        await manager.confirm(99, campaign["id"], campaign["revision"])
        calls.clear()
        await manager.step()
        manager.pause(99, campaign["id"])
        await manager.step()
        self.assertEqual(len(calls), 1)
        restored = BroadcastManager(manager.runtime, {99})
        restored.enqueue = manager.enqueue
        self.assertEqual(restored.get(99, campaign["id"])["state"], "PAUSED")
        await restored.step()
        self.assertEqual(len(calls), 1)
        restored.resume(99, campaign["id"])
        await restored.step()
        await restored.step()
        self.assertEqual(len(calls), 3)
        self.assertEqual(restored.stats(99, campaign["id"])["counts"], {"API_ACCEPTED": 3})

    async def test_resume_does_not_override_future_schedule(self):
        manager, _, _, _ = self.fixture()
        campaign = await self.campaign(manager)
        manager.schedule(99, campaign["id"], time.time() + 3600)
        await manager.preview(99, campaign["id"])
        campaign = manager.get(99, campaign["id"])
        await manager.confirm(99, campaign["id"], campaign["revision"])
        manager.pause(99, campaign["id"])
        self.assertEqual(manager.resume(99, campaign["id"])["state"], "SCHEDULED")

    async def test_button_is_bound_to_authorized_admin_and_current_revision(self):
        manager, _, _, _ = self.fixture()
        manager.admins = frozenset({99, 100})
        campaign = await self.campaign(manager)
        data = campaign_button(99, "Подтвердить", campaign, "confirm")["callback_data"]
        await manager.handle(self.callback(100, data))
        self.assertEqual(manager.get(99, campaign["id"])["state"], "DRAFT")
        await manager.handle(self.callback(99, data))
        self.assertEqual(manager.get(99, campaign["id"])["state"], "RUNNING")
        await manager.handle(self.callback(99, data))
        self.assertEqual(manager.stats(99, campaign["id"])["total"], 2)

    async def test_already_sent_campaign_cannot_be_edited(self):
        manager, _, _, _ = self.fixture(1)
        campaign = await self.campaign(manager)
        await manager.confirm(99, campaign["id"], campaign["revision"])
        with self.assertRaises(ValueError):
            manager.content(99, campaign["id"], {"text": "Изменение"})

    async def test_zero_audience_has_explicit_distinct_status(self):
        manager, _, _, _ = self.fixture(0)
        campaign = await self.campaign(manager)
        await manager.confirm(99, campaign["id"], campaign["revision"])
        self.assertEqual(manager.get(99, campaign["id"])["state"], "COMPLETED_WITH_ZERO_RECIPIENTS")

    async def test_manual_repeat_requires_warning_then_new_preview_and_confirmation(self):
        manager, _, calls, _ = self.fixture(1)
        campaign = await self.campaign(manager)
        await manager.confirm(99, campaign["id"], campaign["revision"])
        await manager.step()
        original = manager.get(99, campaign["id"])
        await manager.handle(self.callback(99, campaign_button(99, "Повтор", original, "resend")["callback_data"]))
        warning = [payload for _, payload in calls if "Повторная рассылка" in payload.get("text", "")][-1]
        self.assertEqual(manager.db.execute("SELECT count(*) FROM jb_campaigns").fetchone()[0], 1)
        callback = warning["reply_markup"]["inline_keyboard"][0][0]["callback_data"]
        await manager.handle(self.callback(99, callback))
        await manager.handle(self.callback(99, callback))
        self.assertEqual(manager.db.execute("SELECT count(*) FROM jb_campaigns").fetchone()[0], 2)
        ident = manager.db.execute("SELECT id FROM jb_campaigns WHERE id<>?", (original["id"],)).fetchone()[0]
        duplicate = manager.get(99, ident)
        self.assertEqual(duplicate["state"], "DRAFT")
        self.assertEqual(duplicate["manual_repeat_of"], original["id"])
        self.assertNotIn("automatic", duplicate)
        self.assertEqual(manager.stats(99, original["id"])["counts"], {"API_ACCEPTED": 1})
        self.assertEqual(manager.stats(99, ident)["total"], 0)

    async def test_announcement_starts_short_and_recipient_expands_and_collapses(self):
        manager, _, calls, _ = self.fixture(1)
        from release_announcements import load_notes
        await manager.handle(self.private(99, "/announce_update " + load_notes()["version"].removesuffix(" RC")))
        ident = manager.db.execute("SELECT id FROM jb_campaigns").fetchone()[0]
        campaign = manager.get(99, ident)
        self.assertIn("Подробнее", campaign["payload"]["text"])
        self.assertEqual(campaign["payload"]["reply_markup"]["inline_keyboard"][0][0]["callback_data"], f"jbp:{ident}:full")

        await manager.confirm(99, ident, campaign["revision"])
        calls.clear()
        await manager.step()
        sent = [c for c in calls if c[0] == "sendMessage"]
        self.assertEqual(len(sent), 1)
        self.assertIn("Подробнее", sent[0][1]["reply_markup"]["inline_keyboard"][0][0]["text"])

        # Recipient (user 1, non-admin) expands in place, then collapses back.
        calls.clear()
        expand_cb = {"callback_query": {"id": "q1", "from": {"id": 1}, "data": f"jbp:{ident}:full",
                                        "message": {"message_id": 77, "chat": {"id": 1, "type": "private"}, "from": {"id": 123, "is_bot": True}}}}
        self.assertTrue(await manager.handle(expand_cb))
        edits = [c for c in calls if c[0] == "editMessageText"]
        self.assertEqual(len(edits), 1)
        self.assertEqual(edits[0][1]["message_id"], 77)
        self.assertIn("Известные ограничения", edits[0][1]["text"])
        self.assertEqual(edits[0][1]["reply_markup"]["inline_keyboard"][0][0]["text"], "Свернуть")
        self.assertEqual(edits[0][1]["reply_markup"]["inline_keyboard"][0][0]["callback_data"], f"jbp:{ident}:short")

        calls.clear()
        collapse_cb = {"callback_query": {"id": "q2", "from": {"id": 1}, "data": f"jbp:{ident}:short",
                                          "message": {"message_id": 77, "chat": {"id": 1, "type": "private"}, "from": {"id": 123, "is_bot": True}}}}
        self.assertTrue(await manager.handle(collapse_cb))
        edits = [c for c in calls if c[0] == "editMessageText"]
        self.assertEqual(len(edits), 1)
        self.assertIn("Подробнее", edits[0][1]["text"])
        self.assertEqual(edits[0][1]["reply_markup"]["inline_keyboard"][0][0]["text"], "Подробнее")

        # Unrelated user 999 cannot expand or edit anything.
        calls.clear()
        stranger_cb = {"callback_query": {"id": "q3", "from": {"id": 999}, "data": f"jbp:{ident}:full",
                                          "message": {"message_id": 77, "chat": {"id": 999, "type": "private"}, "from": {"id": 123, "is_bot": True}}}}
        self.assertTrue(await manager.handle(stranger_cb))
        self.assertFalse(any(c[0] == "editMessageText" for c in calls))

    async def test_large_manual_post_collapses_preserves_entities_and_custom_buttons(self):
        manager, _, calls, _ = self.fixture(1)
        lead = "Обновление готово!\n\n"
        body = "\n".join(f"Пункт {i}: подробное описание улучшения работы архива и уведомлений." for i in range(1, 10))
        tail = "\nПодробнее на сайте"
        full_text = lead + body + tail
        entities = [
            {"type": "bold", "offset": 0, "length": 18},
            {"type": "text_link", "offset": len(lead + body) + 1, "length": len("Подробнее на сайте"), "url": "https://example.org/notes"},
        ]
        campaign = manager.create(99, "updates")
        ident = campaign["id"]
        manager.content(99, ident, {"text": full_text, "entities": entities})
        manager.add_button(99, ident, "Открыть сайт", "https://example.org/notes")
        stored = manager.get(99, ident)
        self.assertIn("post_views", stored)
        self.assertLess(len(stored["payload"]["text"]), len(full_text))
        self.assertIn("Нажмите «Подробнее», чтобы прочитать целиком.", stored["payload"]["text"])
        self.assertEqual(stored["payload"]["entities"][0], {"type": "bold", "offset": 0, "length": 18})
        self.assertEqual(stored["payload"]["entities"][1]["type"], "italic")
        rows = stored["payload"]["reply_markup"]["inline_keyboard"]
        self.assertEqual([r[0]["text"] for r in rows], ["Подробнее", "Открыть сайт"])

        # Admin can expand in preview and recipient after send; duplicate rewrites jbp:<new_id>:.
        await manager.preview(99, ident)
        current = manager.get(99, ident)
        await manager.confirm(99, ident, current["revision"])
        await manager.step()
        calls.clear()
        self.assertTrue(await manager.handle({
            "callback_query": {"id": "q4", "from": {"id": 1}, "data": f"jbp:{ident}:full",
                               "message": {"message_id": 88, "chat": {"id": 1, "type": "private"}, "from": {"id": 123, "is_bot": True}}}
        }))
        edit = [c[1] for c in calls if c[0] == "editMessageText"][0]
        self.assertEqual(edit["text"], full_text)
        self.assertEqual(edit["entities"], entities)
        self.assertEqual([r[0]["text"] for r in edit["reply_markup"]["inline_keyboard"]], ["Свернуть", "Открыть сайт"])

        done = manager.get(99, ident)
        dup = manager.duplicate(99, ident, done["revision"])
        self.assertEqual(dup["payload"]["reply_markup"]["inline_keyboard"][0][0]["callback_data"], f"jbp:{dup['id']}:full")
        self.assertEqual(dup["post_views"]["full"]["reply_markup"]["inline_keyboard"][0][0]["callback_data"], f"jbp:{dup['id']}:short")

        # Short manual post stays untouched without Подробнее button.
        short_camp = manager.create(99, "news")
        manager.content(99, short_camp["id"], {"text": "Короткая заметка без сворачивания."})
        short_stored = manager.get(99, short_camp["id"])
        self.assertNotIn("post_views", short_stored)
        self.assertNotIn("reply_markup", short_stored["payload"])

    async def test_preview_and_menu_cards_are_polished_and_edit_in_place(self):
        manager, _, calls, _ = self.fixture(1)
        from release_announcements import load_notes
        await manager.handle(self.private(99, "/broadcast"))
        home_payload = calls[-1][1]
        self.assertEqual(home_payload.get("parse_mode"), "HTML")
        self.assertIn("<blockquote><b>Сводка</b>", home_payload["text"])
        self.assertEqual(len(home_payload["reply_markup"]["inline_keyboard"]), 4)

        calls.clear()
        await manager.handle(self.private(99, "/announce_update " + load_notes()["version"].removesuffix(" RC")))
        preview_card = [p for m, p in calls if m == "preview:sendMessage" and "Предпросмотр" in p.get("text", "")][-1]
        self.assertEqual(preview_card.get("parse_mode"), "HTML")
        self.assertIn("<blockquote><b>Аудитория</b>", preview_card["text"])
        self.assertNotIn("\n\n\n", preview_card["text"])
        mode_row = preview_card["reply_markup"]["inline_keyboard"][0]
        self.assertEqual([b["text"] for b in mode_row], ["○ Кратко", "✓ Стандарт", "○ Подробно"])

        def cb_with_mid(data, mid=55):
            return {"callback_query": {"id": "cb-" + data, "from": {"id": 99}, "data": data,
                                       "message": {"message_id": mid, "chat": {"id": 99, "type": "private"}, "from": {"id": 123, "is_bot": True}}}}

        def preview_calls():
            return [(m, p) for m, p in calls if m.startswith("preview:")]

        calls.clear()
        await manager.handle(cb_with_mid("jbm:99:settings:0", 55))
        method, payload = preview_calls()[-1]
        self.assertEqual(method, "preview:editMessageText")
        self.assertEqual(payload["message_id"], 55)
        self.assertIn("✓ Стандарт", [b["text"] for b in payload["reply_markup"]["inline_keyboard"][1]])

        calls.clear()
        await manager.handle(cb_with_mid("jbm:99:modecompact:0", 55))
        method, payload = preview_calls()[-1]
        self.assertEqual(method, "preview:editMessageText")
        self.assertEqual(payload["message_id"], 55)
        self.assertIn("✓ Кратко", [b["text"] for b in payload["reply_markup"]["inline_keyboard"][1]])

        calls.clear()
        await manager.handle(cb_with_mid("jbm:99:home:0", 55))
        method, payload = preview_calls()[-1]
        self.assertEqual(method, "preview:editMessageText")
        self.assertEqual(payload["message_id"], 55)
        self.assertIn("<blockquote><b>Сводка</b>", payload["text"])

        # Fallback without message_id still sends a fresh message cleanly.
        calls.clear()
        await manager.handle(self.callback(99, "jbm:99:home:0"))
        method, payload = preview_calls()[-1]
        self.assertEqual(method, "preview:sendMessage")
        self.assertNotIn("message_id", payload)

    async def test_single_message_flow_for_update_modes_expand_prompts_and_back(self):
        manager, _, calls, _ = self.fixture(1)
        await manager.handle(self.private(99, "/broadcast"))
        self.assertEqual(calls[-1][0], "preview:sendMessage")

        def cb(data, mid=55):
            return {"callback_query": {"id": "cb-" + data, "from": {"id": 99}, "data": data,
                                       "message": {"message_id": mid, "chat": {"id": 99, "type": "private"}, "from": {"id": 123, "is_bot": True}}}}

        def preview_calls():
            return [(m, p) for m, p in calls if m.startswith("preview:")]

        # 1. Click "🚀 Обновление" -> edits message 55 into combined preview + controls (no extra messages).
        calls.clear()
        await manager.handle(cb("jbm:99:update:0", 55))
        pcalls = preview_calls()
        self.assertEqual(len(pcalls), 1)
        self.assertEqual(pcalls[0][0], "preview:editMessageText")
        self.assertEqual(pcalls[0][1]["message_id"], 55)
        self.assertIn("Предпросмотр", pcalls[0][1]["text"])
        self.assertIn("Что нового", pcalls[0][1]["text"])
        labels = [b["text"] for row in pcalls[0][1]["reply_markup"]["inline_keyboard"] for b in row]
        self.assertIn("↓ Подробнее", labels)
        self.assertIn("‹ Назад", labels)
        ident = manager.db.execute("SELECT id FROM jb_campaigns").fetchone()[0]
        rev = manager.get(99, ident)["revision"]

        # 2. Expand post preview inside the same message.
        calls.clear()
        await manager.handle(cb(f"jbc:99:{ident}:{rev}:expand", 55))
        pcalls = preview_calls()
        self.assertEqual(len(pcalls), 1)
        self.assertEqual(pcalls[0][0], "preview:editMessageText")
        self.assertIn("Известные ограничения", pcalls[0][1]["text"])
        labels = [b["text"] for row in pcalls[0][1]["reply_markup"]["inline_keyboard"] for b in row]
        self.assertIn("↑ Свернуть", labels)

        # 3. Collapse back inside the same message.
        calls.clear()
        await manager.handle(cb(f"jbc:99:{ident}:{rev}:collapse", 55))
        pcalls = preview_calls()
        self.assertEqual(len(pcalls), 1)
        self.assertEqual(pcalls[0][0], "preview:editMessageText")
        labels = [b["text"] for row in pcalls[0][1]["reply_markup"]["inline_keyboard"] for b in row]
        self.assertIn("↓ Подробнее", labels)

        # 4. Switch announcement mode -> edits the same message, zero new messages.
        calls.clear()
        await manager.handle(cb(f"jbc:99:{ident}:{rev}:compact", 55))
        pcalls = preview_calls()
        self.assertEqual(len(pcalls), 1)
        self.assertEqual(pcalls[0][0], "preview:editMessageText")
        labels = [b["text"] for row in pcalls[0][1]["reply_markup"]["inline_keyboard"] for b in row]
        self.assertIn("✓ Кратко", labels)
        rev = manager.get(99, ident)["revision"]

        # 5. Open schedule prompt -> edits the same message with "‹ Назад" button.
        calls.clear()
        await manager.handle(cb(f"jbc:99:{ident}:{rev}:schedule", 55))
        pcalls = preview_calls()
        self.assertEqual(len(pcalls), 1)
        self.assertEqual(pcalls[0][0], "preview:editMessageText")
        self.assertEqual(pcalls[0][1]["reply_markup"]["inline_keyboard"],
                         [[{"text": "‹ Назад", "callback_data": f"jbc:99:{ident}:{rev}:back"}]])
        self.assertIsNotNone(manager.store.get("jb_admin_input", 99))

        # 6. Click "‹ Назад" -> clears pending input and restores preview in the same message.
        calls.clear()
        await manager.handle(cb(f"jbc:99:{ident}:{rev}:back", 55))
        pcalls = preview_calls()
        self.assertEqual(len(pcalls), 1)
        self.assertEqual(pcalls[0][0], "preview:editMessageText")
        self.assertIn("Предпросмотр", pcalls[0][1]["text"])
        self.assertIsNone(manager.store.get("jb_admin_input", 99))

        # 7. Back to home -> edits the same message.
        calls.clear()
        await manager.handle(cb("jbm:99:home:0", 55))
        self.assertEqual(preview_calls()[0][0], "preview:editMessageText")
        self.assertIn("<blockquote><b>Сводка</b>", preview_calls()[0][1]["text"])

        # 8. Create -> choose category -> Back to create clears input and cancels empty draft.
        calls.clear()
        await manager.handle(cb("jbm:99:create:0", 55))
        await manager.handle(cb("jbm:99:newnews:0", 55))
        news_id = manager.store.get("broadcast_input", 99)["id"]
        await manager.handle(cb("jbm:99:create:0", 55))
        self.assertTrue(all(m == "preview:editMessageText" and p["message_id"] == 55 for m, p in preview_calls()))
        self.assertIsNone(manager.store.get("broadcast_input", 99))
        self.assertEqual(manager.get(99, news_id)["state"], "CANCELLED")

    async def test_jbp_toggle_enforces_admin_ownership_delivery_status_and_shape(self):
        manager, _, calls, _ = self.fixture(2)
        manager.admins = frozenset({99, 100})
        long_body = "СЕКРЕТНЫЙ ЧЕРНОВИК\n" + "\n".join(
            f"Строка {i}: подробное внутреннее описание обновления для проверки прав." for i in range(1, 10)
        )
        draft = manager.create(99, "updates")
        draft_id = draft["id"]
        manager.content(99, draft_id, {"text": long_body})

        # Another configured admin cannot expand admin 99's private draft.
        calls.clear()
        await manager.handle({"callback_query": {
            "id": "q-admin2", "from": {"id": 100}, "data": f"jbp:{draft_id}:full",
            "message": {"message_id": 10, "chat": {"id": 100, "type": "private"}, "from": {"id": 123, "is_bot": True}},
        }})
        self.assertFalse(any(c[0] == "editMessageText" for c in calls))

        # Owner admin 99 can expand own draft.
        calls.clear()
        await manager.handle({"callback_query": {
            "id": "q-admin1", "from": {"id": 99}, "data": f"jbp:{draft_id}:full",
            "message": {"message_id": 10, "chat": {"id": 99, "type": "private"}, "from": {"id": 123, "is_bot": True}},
        }})
        self.assertEqual(sum(1 for c in calls if c[0] == "editMessageText"), 1)

        # Cancelled campaign recipient (status=SKIPPED) cannot read full text via jbp:.
        cancelled = manager.create(99, "updates")
        cancelled_id = cancelled["id"]
        manager.content(99, cancelled_id, {"text": long_body})
        await manager.preview(99, cancelled_id)
        await manager.confirm(99, cancelled_id, manager.get(99, cancelled_id)["revision"])
        manager.cancel(99, cancelled_id)
        calls.clear()
        await manager.handle({"callback_query": {
            "id": "q-skip", "from": {"id": 1}, "data": f"jbp:{cancelled_id}:full",
            "message": {"message_id": 14, "chat": {"id": 1, "type": "private"}, "from": {"id": 123, "is_bot": True}},
        }})
        self.assertFalse(any(c[0] == "editMessageText" for c in calls))

        # Malformed non-dict message does not raise AttributeError when calling helper directly.
        self.assertTrue(await manager._handle_post_toggle(99, {"id": "q-bad", "message": "bad"}, f"jbp:{draft_id}:full"))


if __name__ == "__main__":
    unittest.main()
