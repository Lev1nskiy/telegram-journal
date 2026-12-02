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


if __name__ == "__main__":
    unittest.main()
