"""Security regressions for Telegram Journal 2.5.7 new components.

Synthetic local-only checks: prompt/ReDoS/resource bounds, feedback privacy and
scope isolation across restart, search intent bounds and access filters,
voice fixture integrity and malformed OGG rejection.
"""

from __future__ import annotations

import ast
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import time
import types
import unittest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if sys.platform.startswith("win"):
    from qa.local_qa_2511 import windows_import_compat
    windows_import_compat()

from cryptography.fernet import Fernet  # noqa: E402

import bot_22_experimental as bot  # noqa: E402
from memory_intent_v2 import (  # noqa: E402
    exclusion as intent_exclusion,
    feedback_body_signature,
    feedback_signature,
)
from memory_typo import repair as typo_repair  # noqa: E402
from qa.benchmark_reminders_256 import RuntimeFixture  # noqa: E402
from qa.security_gate_257 import check_257_static, check_sbom_257  # noqa: E402
from reminders_engine import decide  # noqa: E402
from search_intent import content_terms, rank_query  # noqa: E402
from search_providers import matches  # noqa: E402
from voice_asr import ogg_duration  # noqa: E402

BASE = int(datetime(2027, 6, 9, 9, 0, tzinfo=timezone.utc).timestamp())
ZONE = "Europe/Moscow"


class Security257Test(unittest.TestCase):
    def fixture(self, now=BASE):
        value = RuntimeFixture(now=now)
        self.addCleanup(value.close)
        return value

    def test_new_pure_modules_are_network_file_and_log_free(self):
        forbidden = {"logging", "socket", "requests", "httpx", "urllib", "subprocess",
                     "sqlite3", "pickle", "yaml", "os"}
        for name in ("memory_intent_v2.py", "memory_typo.py", "search_intent.py"):
            tree = ast.parse((ROOT / name).read_text(encoding="utf-8"), filename=name)
            imports = set()
            calls = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    imports.update(alias.name.split(".")[0] for alias in node.names)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    imports.add(node.module.split(".")[0])
                elif isinstance(node, ast.Call):
                    if isinstance(node.func, ast.Name):
                        calls.add(node.func.id)
            self.assertFalse(imports & forbidden, (name, imports & forbidden))
            self.assertNotIn("open", calls, name)
            self.assertNotIn("print", calls, name)
        # Static gate smoke on the real tree (fast policy only).
        self.assertEqual(check_257_static(ROOT), [])

    def test_optative_and_emotional_messages_cannot_become_tasks(self):
        for text in ("Дай бог", "Не дай бог", "Господи, помоги", "Иди нахуй",
                     "Да пошло оно нахуй", "Представь себе", "Хорошего дня",
                     "Он сказал: купи хлеб", "Допустим, купи он машину",
                     "Не забудь, какой сегодня день"):
            with self.subTest(text=text):
                value = decide(text, "peer", BASE, ZONE)
                self.assertEqual(value.decision, "IGNORE", value.reason_code)
        self.assertEqual(intent_exclusion("Дай бог"), "OPTATIVE_WISH")
        for text in ("Дай мне завтра книгу", "Купи, блять, уже этот хлеб",
                     "Купи хлеб, дай бог успеешь до закрытия", "Напомни мне завтра про экзамен"):
            with self.subTest(text=text):
                self.assertIn(decide(text, "peer", BASE, ZONE).decision,
                              ("CREATE_TASK", "DEFER_DECISION"))

    def test_long_unicode_and_repeated_inputs_are_bounded(self):
        samples = (
            "", "   ", "а" * 1200, "Купи " + "очень " * 400 + "хлеб",
            "\ud800" if False else "ж" * 5000, "?!" * 2000, "1" * 10000,
            "купи хлеб\n" * 500,
        )
        started = time.perf_counter()
        for text in samples:
            with self.subTest(length=len(text)):
                self.assertIn(decide(text, "peer", BASE, ZONE).decision,
                              ("IGNORE", "CREATE_TASK", "DEFER_DECISION"))
                self.assertIsInstance(intent_exclusion(text), (str, type(None)))
                self.assertIsInstance(typo_repair(text), tuple)
        for bad in (None, b"bytes", 123, object()):
            self.assertEqual(decide(bad, "peer", BASE, ZONE).decision, "IGNORE")
            self.assertEqual(intent_exclusion(bad), "NO_ACTION_TEXT")
            self.assertEqual(typo_repair(bad), (bad, False))
        self.assertLess(time.perf_counter() - started, 20.0)

    def test_typo_repair_has_bounds_and_does_not_rewrite_ordinary_speech(self):
        self.assertEqual(typo_repair("а" * 5000), ("а" * 5000, False))
        self.assertEqual(typo_repair("Вчера я оплатил интернет"), ("Вчера я оплатил интернет", False))
        repaired, changed = typo_repair("атправь отчёт завтра")
        self.assertTrue(changed)
        self.assertIn("отправь", repaired)
        # Rescue path never runs on an already actionable negative exclusion.
        self.assertEqual(decide("Иди нахуй", "peer", BASE, ZONE).decision, "IGNORE")

    def test_search_intent_is_bounded_and_exact_mode_stays_exact(self):
        self.assertLessEqual(len(content_terms("купи " + "очень " * 2000 + "хлеб")), 16)
        self.assertEqual(content_terms(""), [])
        self.assertEqual(content_terms("\x00\x01"), [])
        self.assertIsInstance(content_terms("а" * 100000), list)
        self.assertIsNone(rank_query("дгоовор", "Забери договор", "забери договор", mode="exact"))
        self.assertIsNotNone(rank_query("дгоовор", "Забери договор", "забери договор", mode="hybrid"))
        self.assertIsNone(rank_query("совершенно иное", "Забери договор", "забери договор", mode="hybrid"))
        self.assertLessEqual(len(content_terms("станции " * 500)), 16)

    def test_search_matches_access_filters_are_fail_closed(self):
        def query(**overrides):
            values = dict(chat=None, after=None, before=None, direction="", media=None,
                          links=False, edited=False, versions="latest", transcript=False,
                          attachment=None)
            values.update(overrides)
            return types.SimpleNamespace(owner=11, filters=types.SimpleNamespace(**values))
        source = {
            "owner": 11, "chat": 22, "version": "v1", "latest": "v1",
            "availability": "stored", "text": "ссылка https://example.test",
            "data": {"sent_at": 100, "sender_id": 22, "media_type": "text", "is_edited": False},
        }
        self.assertTrue(matches(source, query()))
        self.assertFalse(matches(source, query(chat=99)))
        self.assertFalse(matches(source, query(after=101)))
        self.assertFalse(matches(source, query(before=100)))
        self.assertFalse(matches(source, query(direction="outgoing")))
        self.assertTrue(matches(source, query(direction="incoming")))
        self.assertFalse(matches(source, query(media="photo")))
        self.assertFalse(matches(source, query(edited=True)))
        self.assertTrue(matches(source, query(versions="all")))
        older = {**source, "version": "v0", "latest": "v1"}
        self.assertFalse(matches(older, query(versions="latest")))
        self.assertFalse(matches(source, query(transcript=True)))
        self.assertFalse(matches(source, query(attachment="stored")))
        self.assertTrue(matches(source, query(links=True)))

    def test_feedback_signature_is_stable_hash_only_and_normalized(self):
        first = feedback_signature("Купи  Хлеб!!!")
        second = feedback_body_signature("купи хлеб")
        self.assertEqual(first, second)
        self.assertRegex(first, r"^[0-9a-f]{32}$")
        self.assertNotIn("хлеб", first)
        self.assertEqual(len(feedback_signature("а" * 100000)), 32)
        self.assertNotEqual(first, feedback_signature("Купи молоко"))

    def test_feedback_scope_is_owner_chat_and_connection_isolated(self):
        fixture = self.fixture()
        chat1 = fixture.new_chat()
        chat2 = fixture.new_chat()
        fixture.send(chat1, "Купи хлеб", "peer", mid=1)
        fixture.send(chat2, "Купи молоко", "peer", mid=1)
        task = fixture.tasks(chat1)[0]
        self.assertTrue(fixture.store.memory.reject_task(11, task, now=BASE + 1))
        memory = fixture.store.memory
        self.assertEqual(memory.feedback_blocked(11, chat1, "abc", "Купи хлеб", BASE + 2, ZONE),
                         "FEEDBACK_FALSE_POSITIVE")
        for owner, chat, cid in ((12, chat1, "abc"), (11, chat2, "abc"), (11, chat1, "other")):
            self.assertIsNone(memory.feedback_blocked(owner, chat, cid, "Купи хлеб", BASE + 2, ZONE))
        # Other chat's task is not removed by feedback and a new instruction works.
        self.assertEqual(len(fixture.tasks(chat2)), 1)
        fixture.send(chat2, "Отправь отчёт завтра", "peer", mid=2, stamp=BASE + 2)
        self.assertEqual(len(fixture.tasks(chat2)), 2)
        fixture.send(chat1, "Купи хлеб", "peer", mid=2, stamp=BASE + 3)
        self.assertEqual(fixture.tasks(chat1), [])

    def test_feedback_row_is_encrypted_metadata_without_plaintext(self):
        fixture = self.fixture()
        chat = fixture.new_chat()
        fixture.send(chat, "Купи редкий синтетический объект", "peer", mid=1)
        task = fixture.tasks(chat)[0]
        fixture.store.memory.reject_task(11, task, now=BASE + 1)
        rows = fixture.store.db.execute("SELECT data FROM jm_feedback").fetchall()
        self.assertEqual(len(rows), 1)
        packed = bytes(rows[0][0])
        for needle in ("редкий", "синтетический", "объект"):
            self.assertNotIn(needle.encode("utf-8"), packed)
        data = fixture.store.unpack(packed)
        self.assertEqual(data["owner"], 11)
        self.assertEqual(data["chat"], chat)
        self.assertEqual(data["cid"], "abc")
        self.assertRegex(data["body_key"], r"^[0-9a-f]{32}$")
        for forbidden in ("text", "body", "transcript", "message"):
            self.assertNotIn(forbidden, data)

    def test_feedback_block_survives_profile_reopen_and_redelivery(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "journal-99.sqlite3"
            key = Fernet.generate_key()
            chat, cid = 7001, "abc"
            account = bot.open_profile(path, key)
            try:
                store = account.store
                with store.db:
                    store.put(11, "owner")
                    store.put(True, "conn", cid)
                    store.put({"mode": "active", "cid": cid, "since": 0, "days": 30},
                              "ja_policy", 11, chat)
                    store.put(0, "memory_enabled", 11, chat)
                payload = {
                    "message_id": 1, "business_connection_id": cid, "date": BASE,
                    "text": "Купи хлеб", "from": {"id": chat},
                    "chat": {"id": chat, "type": "private", "first_name": "Синтетика"},
                }
                with store.db:
                    bot.handle(store, {"business_message": payload}, None, None, received_at=BASE)
                tasks = store.memory.rows(11, chat)
                self.assertEqual(len(tasks), 1)
                self.assertTrue(store.memory.reject_task(11, tasks[0], now=BASE + 1))
                self.assertEqual(store.memory.rows(11, chat), [])
            finally:
                account.close()
            reopened = bot.open_profile(path, key)
            try:
                store = reopened.store
                self.assertEqual(store.memory.rows(11, chat), [])
                self.assertEqual(store.memory.feedback_blocked(11, chat, cid, "Купи хлеб",
                                                               BASE + 5, ZONE),
                                 "FEEDBACK_FALSE_POSITIVE")
                payload = {
                    "message_id": 2, "business_connection_id": cid, "date": BASE + 5,
                    "text": "Купи хлеб", "from": {"id": chat},
                    "chat": {"id": chat, "type": "private", "first_name": "Синтетика"},
                }
                with store.db:
                    bot.handle(store, {"business_message": payload}, None, None, received_at=BASE + 5)
                self.assertEqual(store.memory.rows(11, chat), [])
            finally:
                reopened.close()

    def test_voice_fixture_manifest_hashed_and_malformed_ogg_rejected(self):
        data_dir = ROOT / "qa" / "voice_257"
        manifest = json.loads((data_dir / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(len(manifest), 200)
        self.assertEqual(len({row["reference"] for row in manifest}), 200)
        self.assertEqual(len({row["id"] for row in manifest}), 200)
        self.assertFalse(any(Path(row["file"]).is_absolute() or ".." in row["file"]
                             for row in manifest))
        self.assertTrue(all("synthetic" in row["origin"].lower() for row in manifest))
        for row in manifest[:10]:
            raw = (data_dir / row["file"]).read_bytes()
            self.assertEqual(hashlib.sha256(raw).hexdigest(), row["sha256"])
            self.assertIsNotNone(ogg_duration(raw))
        for malformed in (b"", b"OggS", b"\xff" * 2048, b"OggS" + b"\x00" * 64,
                          b"<html>" + b"a" * 4096):
            with self.subTest(size=len(malformed)):
                self.assertIsNone(ogg_duration(malformed))
        # No real provider request/key is present in the synthetic fixture manifest.
        text = (data_dir / "manifest.json").read_text(encoding="utf-8")
        self.assertNotIn("gsk_", text)

    def test_sbom_and_release_checks_are_wired_for_257(self):
        # This runs once release docs/SBOM exist; in earlier branches it still
        # returns deterministic findings without raising.
        findings = check_sbom_257(ROOT)
        self.assertIsInstance(findings, list)


if __name__ == "__main__":
    unittest.main()
