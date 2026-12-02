"""Лимиты, временные ошибки чтения и отказ от автоматического повтора неизвестного."""
import sqlite3
import time
import unittest
from qa import test_broadcast_247 as fixtures


class RecoveryTest(unittest.IsolatedAsyncioTestCase):
    def fixture(self):
        helper=fixtures.CampaignTest();self.addCleanup(helper.doCleanups)
        return helper.fixture(1)

    async def ready(self, manager):
        campaign=manager.create(99)
        manager.content(99,campaign['id'],{'text':'synthetic'})
        await manager.preview(99,campaign['id'])
        await manager.confirm(99,campaign['id'],manager.get(99,campaign['id'])['revision'])
        return campaign['id']

    async def test_profile_read_failure_is_bounded_and_diagnostic(self):
        manager,_,calls,_=self.fixture()
        ident=await self.ready(manager);calls.clear()
        async def unavailable(*args,**kwargs):raise sqlite3.OperationalError('synthetic locked')
        manager.runtime.work=unavailable
        for _ in range(5):
            manager.db.execute('UPDATE jb_deliveries SET due=0')
            await manager.step()
        stats=manager.stats(99,ident)
        self.assertEqual(stats['counts'],{'FAILED':1})
        self.assertEqual(stats['errors'],{'profile_read_failed':1})
        self.assertEqual(calls,[])

    async def test_two_campaigns_share_durable_per_chat_limit(self):
        manager,_,calls,_=self.fixture()
        first=await self.ready(manager);second=await self.ready(manager);calls.clear()
        await manager.step();await manager.step()
        self.assertEqual(len(calls),1)
        self.assertEqual(sum(manager.stats(99,ident)['counts'].get('API_ACCEPTED',0) for ident in (first,second)),1)
        manager.db.execute('UPDATE jb_recipient_rate SET next_at=0')
        manager.db.execute('UPDATE jb_deliveries SET due=0')
        await manager.step()
        self.assertEqual(len(calls),2)

    async def test_explicit_429_retry_records_http_and_attempts(self):
        manager,_,calls,errors=self.fixture()
        ident=await self.ready(manager);calls.clear()
        errors.append(manager.runtime.bot.ApiError(429,17))
        before=time.time();await manager.step()
        due=manager.db.execute('SELECT due FROM jb_deliveries').fetchone()[0]
        self.assertGreaterEqual(due,before+17)
        manager.db.execute('UPDATE jb_recipient_rate SET next_at=0')
        manager.db.execute('UPDATE jb_deliveries SET due=0')
        await manager.step()
        stats=manager.stats(99,ident)
        self.assertEqual(stats['counts'],{'API_ACCEPTED':1})
        self.assertEqual(stats['attempts'],2)
        self.assertEqual(stats['retries'],1)
