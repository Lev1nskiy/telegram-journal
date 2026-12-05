"""One-time (TTL) media tests."""
import unittest
import bot_22_experimental as bot
from journal_runtime import minimize


class EphemeralMediaTest(unittest.TestCase):
    def test_snapshot_redacts_one_time_media(self):
        one_time = {"photo": [{"file_id": "one-time", "ttl_seconds": 5}]}
        result = bot.snapshot(one_time)
        self.assertNotIn("media", result)
        self.assertNotIn("one-time", repr(result))

    def test_durable_ingress_strips_nested_protected_and_paid_payloads(self):
        for protected in ({'ttl_seconds': 5}, {'paid_media': {}}, {'has_protected_content': True}):
            with self.subTest(protected=protected):
                reply = {**protected, 'message_id': 5, 'caption': 'restricted-caption',
                         'photo': [{'file_id': 'restricted-file'}]}
                self.assertEqual(minimize({'reply_to_message': reply})['reply_to_message']['message_id'], 5)
                self.assertNotIn('restricted', repr(minimize({'reply_to_message': reply})))


if __name__ == "__main__":
    unittest.main()
