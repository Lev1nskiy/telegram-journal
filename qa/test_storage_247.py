import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
from journal_storage import MediaBudget


class MediaBudgetTest(unittest.TestCase):
    def test_global_reservations_and_low_disk_never_remove_retained_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);data=root/'journal-99.sqlite3';data.write_bytes(b'retained')
            budget=MediaBudget(root,99,quota=100000,reserve=1000)
            with patch('journal_storage.shutil.disk_usage',return_value=SimpleNamespace(free=100000)):
                one,charge=budget.claim(20000);two,charge2=budget.claim(20000)
                self.assertEqual(one,20000);self.assertLess(two,one)
                budget.release(charge);budget.release(charge2);self.assertEqual(budget.reserved,0)
            with patch('journal_storage.shutil.disk_usage',return_value=SimpleNamespace(free=999)):
                self.assertEqual(budget.claim(1000),(0,0))
            self.assertEqual(data.read_bytes(),b'retained')

    def test_usage_is_scoped_to_current_bot_profiles_and_wal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'journal-99.sqlite3').write_bytes(b'123')
            folder=root/'accounts-99';folder.mkdir();(folder/'journal-99-11.sqlite3-wal').write_bytes(b'12345')
            outside=root/'accounts-100';outside.mkdir();(outside/'journal-100-1.sqlite3').write_bytes(b'other')
            self.assertEqual(MediaBudget(root,99).usage(),8)
