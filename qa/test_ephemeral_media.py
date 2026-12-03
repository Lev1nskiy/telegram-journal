"""One-time (TTL) media tests."""
import unittest
import bot_22_experimental as bot


class EphemeralMediaTest(unittest.TestCase):
    def test_snapshot_keeps_one_time_media(self):
        one_time = {"photo": [{"file_id": "one-time", "ttl_seconds": 5}]}
        result = bot.snapshot(one_time)
        self.assertEqual(result["media"][2], "one-time")


if __name__ == "__main__":
    unittest.main()