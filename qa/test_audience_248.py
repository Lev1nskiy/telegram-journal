"""Аудитория V2: происхождение адреса, миграционные факты и исключения."""
from contextlib import nullcontext
import json
import sqlite3
from types import SimpleNamespace
import unittest

from broadcast_audience import BroadcastAudienceRegistry, delivery_result, observe_private, profile_facts


class Store:
    def __init__(self, owner=1):
        self.values = {("owner",): owner, ("jn_connections",): ["connection"], ("conn", "connection"): True,
                       ("jn_connection", "connection"): {"id": "connection", "user": {"id": owner},
                            "user_chat_id": owner, "is_enabled": True, "observed_at": 100}}
        self.db = nullcontext()

    def get(self, *key):
        return self.values.get(key)

    def put(self, value, *key, **_kwargs):
        self.values[key] = value

    def forget(self, *key):
        self.values.pop(key, None)


class AudienceFactsTest(unittest.TestCase):
    def setUp(self):
        self.store = Store()
        self.account = SimpleNamespace(store=self.store)

    def facts(self):
        return profile_facts(self.account, "updates", 1)

    def test_legacy_active_owner_needs_no_new_start(self):
        self.assertTrue(self.facts()["eligible"])
        self.assertIsNone(self.store.get("broadcast_started", 1))
        self.assertEqual(self.facts()["delivery_permission_state"], "LEGACY_REGISTERED_PROFILE")
        self.assertEqual(self.facts()["delivery_state"], "UNKNOWN")

    def test_previously_started_owner_uses_existing_marker(self):
        self.store.put(True, "broadcast_started", 1)
        self.assertTrue(self.facts()["eligible"])

    def test_new_private_interaction_is_separate_from_start(self):
        self.store.forget("jn_connection", "connection")
        observe_private(self.account, 1)
        self.assertTrue(self.facts()["eligible"])
        self.assertIsNone(self.store.get("broadcast_started", 1))

    def test_multiple_connections_produce_one_recipient(self):
        conn = dict(self.store.get("jn_connection", "connection"), id="second")
        self.store.put(["connection", "second", "second"], "jn_connections")
        self.store.put(True, "conn", "second")
        self.store.put(conn, "jn_connection", "second")
        self.assertEqual(self.facts()["connection_count"], 2)
        self.assertEqual(self.facts()["private_chat_id"], 1)

    def test_no_active_connection(self):
        self.store.put(False, "conn", "connection")
        self.assertEqual(self.facts()["reason"], "NO_ACTIVE_CONNECTION")

    def test_disabled_category(self):
        self.store.put({"updates": False}, "broadcast_preferences", 1)
        self.assertEqual(self.facts()["reason"], "NOTIFICATION_DISABLED")

    def test_blocked_bot(self):
        self.store.put(True, "broadcast_blocked", 1)
        self.assertEqual(self.facts()["reason"], "BOT_BLOCKED")

    def test_private_chat_unavailable(self):
        delivery_result(self.account, "PRIVATE_CHAT_UNAVAILABLE", "chat_not_found")
        self.assertEqual(self.facts()["reason"], "PRIVATE_CHAT_UNAVAILABLE")

    def test_unknown_permission_is_not_fabricated(self):
        self.store.forget("jn_connection", "connection")
        self.assertEqual(self.facts()["reason"], "DELIVERY_UNKNOWN")

    def test_disconnection_wins_over_existing_start(self):
        self.store.put(True, "broadcast_started", 1)
        self.store.put(False, "conn", "connection")
        self.assertFalse(self.facts()["eligible"])

    def test_preferences_change_is_immediate(self):
        self.assertTrue(self.facts()["eligible"])
        self.store.put({"updates": False}, "broadcast_preferences", 1)
        self.assertFalse(self.facts()["eligible"])

    def test_reconnection_with_accurate_facts(self):
        self.store.put(False, "conn", "connection")
        self.assertFalse(self.facts()["eligible"])
        self.store.put(True, "conn", "connection")
        self.assertTrue(self.facts()["eligible"])

    def test_repeat_resolution_does_not_invent_markers_or_mutate_archive(self):
        before = repr(self.store.values)
        for _ in range(3):
            self.assertTrue(self.facts()["eligible"])
        self.assertEqual(repr(self.store.values), before)

    def test_owner_mismatch_is_incomplete(self):
        self.store.put(2, "owner")
        self.assertEqual(self.facts()["reason"], "PROFILE_INCOMPLETE")

    def test_damaged_metadata_is_not_silently_opted_in(self):
        self.store.put("damaged", "broadcast_preferences", 1)
        self.assertEqual(self.facts()["reason"], "PROFILE_INCOMPLETE")

    def test_no_reliable_private_address(self):
        connection = self.store.get("jn_connection", "connection")
        connection.pop("user_chat_id")
        self.assertEqual(self.facts()["reason"], "DELIVERY_UNKNOWN")

    def test_archive_peer_cannot_replace_connection_owner(self):
        self.store.put({"id": "connection", "user": {"id": 555}, "user_chat_id": 555,
                        "is_enabled": True}, "jn_connection", "connection")
        self.assertEqual(self.facts()["reason"], "PROFILE_INCOMPLETE")

    def test_64_bit_address_preserved(self):
        self.store.get("jn_connection", "connection")["user_chat_id"] = 2**40 + 123
        self.assertEqual(self.facts()["private_chat_id"], 2**40 + 123)

    def test_conflicting_connection_addresses_are_unknown(self):
        self.store.put(["connection", "second"], "jn_connections")
        self.store.put(True, "conn", "second")
        self.store.put({"id": "second", "user": {"id": 1}, "user_chat_id": 99,
                        "is_enabled": True}, "jn_connection", "second")
        self.assertEqual(self.facts()["reason"], "DELIVERY_UNKNOWN")

    def test_platform_restriction_is_not_bot_block(self):
        delivery_result(self.account, "PLATFORM_RESTRICTED", "forbidden")
        self.assertEqual(self.facts()["reason"], "PLATFORM_RESTRICTED")
        self.assertIsNone(self.store.get("broadcast_blocked", 1))


class AudienceRegistryTest(unittest.IsolatedAsyncioTestCase):
    async def test_registry_uses_only_registered_profiles_and_disjoint_counts(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("CREATE TABLE journal_accounts(user_id INTEGER PRIMARY KEY,next_tick INTEGER)")
        db.executemany("INSERT INTO journal_accounts VALUES (?,0)", [(1,), (2,), (3,), (4,)])
        profiles = {i: SimpleNamespace(store=Store(i)) for i in (1, 2, 3, 4, 999)}
        profiles[2].store.put(False, "conn", "connection")
        profiles[3].store.put({"updates": False}, "broadcast_preferences", 3)
        profiles[4].store.put(True, "broadcast_blocked", 4)
        calls = []
        async def work(owner, fn, *args):
            calls.append(owner)
            return fn(profiles[owner], *args)
        central = SimpleNamespace(pack=lambda v: json.dumps(v).encode(), unpack=lambda v: json.loads(v))
        runtime = SimpleNamespace(db=db, central=central, work=work, bot=SimpleNamespace(ApiError=RuntimeError))
        registry = BroadcastAudienceRegistry(runtime)
        first = await registry.snapshot("updates")
        second = await registry.snapshot("updates")
        self.assertEqual(first, second)
        self.assertEqual(first["recipients"], [1])
        self.assertEqual(first["profiles"], first["eligible"] + sum(first["excluded"].values()))
        self.assertNotIn(999, calls)
        self.assertFalse((await registry.resolve(999, "updates"))["eligible"])
        self.assertEqual(db.execute("SELECT count(*) FROM jb_audience").fetchone()[0], 4)


if __name__ == "__main__":
    unittest.main(verbosity=2)
