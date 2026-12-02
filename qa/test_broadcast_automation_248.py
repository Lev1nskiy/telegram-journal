import asyncio
import sqlite3
from types import SimpleNamespace
import unittest

from journal_broadcast import BroadcastManager
from qa import test_broadcast_247 as fixtures
from qa.deployment_fixture_248 import SignedFixture


class AutomationTest(unittest.IsolatedAsyncioTestCase):
    def fixture(self, count=2):
        helper = fixtures.CampaignTest()
        self.addCleanup(helper.doCleanups)
        manager, profiles, calls, errors = helper.fixture(count)
        manager.runtime.bot = SimpleNamespace(ApiError=manager.runtime.bot.ApiError, VERSION=SignedFixture().notes['version'])
        return manager, profiles, calls, errors

    async def test_verified_event_creates_and_delivers_complete_announcement(self):
        manager, _, calls, _ = self.fixture()
        event = SignedFixture()
        ident = await manager.ingest_deployment(event.verify())
        self.assertTrue(manager.get(99, ident)["automatic"])
        self.assertEqual(manager.stats(99, ident)["total"], 2)
        await manager.step()
        await manager.step()
        self.assertEqual(manager.stats(99, ident)["counts"], {"API_ACCEPTED": 2})
        self.assertTrue(all("business_connection_id" not in payload for _, payload in calls))
        self.assertIn("успешно установлено", calls[0][1]["text"])

    async def test_user_dict_and_version_change_do_not_create_campaign(self):
        manager, _, _, _ = self.fixture()
        with self.assertRaises(ValueError):
            await manager.ingest_deployment(SignedFixture().event)
        self.assertEqual(manager.db.execute("SELECT count(*) FROM jb_campaigns").fetchone()[0], 0)
        restored = BroadcastManager(manager.runtime, {99})
        self.assertEqual(restored.db.execute("SELECT count(*) FROM jb_campaigns").fetchone()[0], 0)

    async def test_duplicate_events_concurrent_redeploy_and_restart_never_duplicate_campaign(self):
        manager, _, _, _ = self.fixture()
        event = SignedFixture()
        first = await manager.ingest_deployment(event.verify())
        same = await asyncio.gather(*(manager.ingest_deployment(event.verify()) for _ in range(3)))
        self.assertEqual(same, [first] * 3)
        event.event["deployment_id"] = "new-installation-same-release"
        self.assertEqual(await manager.ingest_deployment(event.verify()), first)
        restored = BroadcastManager(manager.runtime, {99})
        self.assertEqual(await restored.ingest_deployment(event.verify()), first)
        self.assertEqual(manager.db.execute("SELECT count(*) FROM jb_campaigns").fetchone()[0], 1)
        self.assertEqual(manager.db.execute("SELECT count(*) FROM jb_deliveries").fetchone()[0], 2)

    async def test_empty_audience_is_not_a_successful_delivery(self):
        manager, _, _, _ = self.fixture(0)
        ident = await manager.ingest_deployment(SignedFixture().verify())
        self.assertEqual(manager.get(99, ident)["state"], "COMPLETED_WITH_ZERO_RECIPIENTS")
        self.assertEqual(manager.stats(99, ident)["counts"], {})

    async def test_disabled_event_stays_disabled_after_settings_change(self):
        manager, _, _, _ = self.fixture()
        event = SignedFixture()
        event.event["announcement_enabled"] = False
        self.assertIsNone(await manager.ingest_deployment(event.verify()))
        self.assertIsNone(await manager.ingest_deployment(event.verify()))
        self.assertEqual(manager.db.execute("SELECT count(*) FROM jb_campaigns").fetchone()[0], 0)

    async def test_admin_can_disable_automatic_announcements(self):
        manager, _, _, _ = self.fixture()
        with manager.db:
            manager.store.put({"automatic_announcements": False}, "jb_admin_settings")
        self.assertIsNone(await manager.ingest_deployment(SignedFixture().verify()))

    async def test_database_read_failure_is_deferred_and_recovered_without_duplicate(self):
        manager, _, _, _ = self.fixture()
        event = SignedFixture()
        snapshot = manager.audience.snapshot
        async def failed(*args, **kwargs):
            raise sqlite3.OperationalError("synthetic busy")
        manager.audience.snapshot = failed
        ident = await manager.ingest_deployment(event.verify())
        self.assertEqual(manager.get(99, ident)["state"], "PREPARING")
        self.assertEqual(manager.stats(99, ident)["total"], 0)
        manager.audience.snapshot = snapshot
        manager.db.execute("UPDATE jb_campaigns SET due=0 WHERE id=?", (ident,))
        await manager.step()
        self.assertEqual(manager.stats(99, ident)["total"], 2)
        self.assertEqual(await manager.ingest_deployment(event.verify()), ident)

    async def test_cancelled_automatic_campaign_never_restarts_on_event_replay(self):
        manager, _, calls, _ = self.fixture()
        event = SignedFixture()
        ident = await manager.ingest_deployment(event.verify())
        manager.cancel(99, ident)
        self.assertEqual(await manager.ingest_deployment(event.verify()), ident)
        await manager.step()
        self.assertEqual(calls, [])
        self.assertEqual(manager.get(99, ident)["state"], "CANCELLED")

    async def test_timeout_remains_unknown_across_restart_and_replay(self):
        manager, _, calls, errors = self.fixture(1)
        event = SignedFixture()
        ident = await manager.ingest_deployment(event.verify())
        errors.append(manager.runtime.bot.ApiError(503, category="timeout"))
        await manager.step()
        restored = BroadcastManager(manager.runtime, {99})
        await restored.ingest_deployment(event.verify())
        await restored.step()
        self.assertEqual(len(calls), 1)
        self.assertEqual(restored.stats(99, ident)["counts"], {"UNKNOWN_DELIVERY": 1})

    async def test_final_report_outbox_is_deduplicated_after_central_ack_replay(self):
        from cryptography.fernet import Fernet
        from broadcast_automation import report
        from bot_22_experimental import Store
        manager, profiles, _, _ = self.fixture(0)
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        profiles[99] = SimpleNamespace(store=Store(db, Fernet.generate_key()))
        # Сначала терминальная кампания с нулевой аудиторией, затем профиль администратора.
        ident = await manager.ingest_deployment(SignedFixture().verify())
        manager.db.execute("INSERT INTO journal_accounts VALUES (99,0)")
        await report(manager, ident)
        self.assertEqual(db.execute("SELECT count(*) FROM queue").fetchone()[0], 1)
        payload = profiles[99].store.unpack(db.execute("SELECT job FROM queue").fetchone()[0])[1]
        self.assertIn("Подходящих получателей нет", payload["text"])
        manager.db.execute("UPDATE jb_auto_reports SET state='PENDING',due=0 WHERE campaign=?", (ident,))
        restored = BroadcastManager(manager.runtime, {99})
        await report(restored, ident)
        self.assertEqual(db.execute("SELECT count(*) FROM queue").fetchone()[0], 1)
        self.assertEqual(manager.db.execute("SELECT state FROM jb_auto_reports WHERE campaign=?", (ident,)).fetchone()[0], "DONE")


if __name__ == "__main__":
    unittest.main()
