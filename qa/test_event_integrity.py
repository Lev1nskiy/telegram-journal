"""Logical archive corruption tests, using own synthetic records only."""
import hashlib
import json
import sqlite3
import subprocess
import sys
import unittest
from pathlib import Path

from archive_search import ArchiveSearch
from ops.check_archive_integrity import audit_archive
from qa import test_dialog_archive as archive_tests


class EventIntegrityTest(unittest.TestCase):
    def setUp(self):
        self.f = archive_tests.ArchiveTest('test_consent_replay_edit_delete_restart_and_scope')
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.f.grant()
        self.f.grant(chat=33)
        self.f.message(1, text='synthetic document for first dialog')
        self.f.message(2, chat=33, text='synthetic report for second dialog')
        self.f.queue()
        self.db = self.f.db
        self.archive = self.f.archive
        self.first, self.second = self.db.execute('SELECT id,latest FROM ja_messages ORDER BY id').fetchall()

    def test_clean_audit_and_deduplication(self):
        self.f.message(1, text='synthetic document for first dialog')
        self.assertEqual(audit_archive(self.archive)['status'], 'PASS')
        self.assertEqual(audit_archive(self.archive)['total_versions'], 2)
        self.assertEqual(self.f.queue(), [])

    def test_authenticated_ciphertext_cannot_be_swapped_between_versions(self):
        self.db.execute('UPDATE ja_versions SET data=(SELECT data FROM ja_versions WHERE id=?) WHERE id=?',
                        (self.second[1], self.first[1]))
        with self.assertRaisesRegex(sqlite3.DataError, '^Archive version identity mismatch$'):
            self.archive.version(self.first[1])
        report = audit_archive(self.archive)
        self.assertEqual(report['status'], 'FAIL')
        self.assertNotIn('synthetic', json.dumps(report))
        self.assertNotIn('business_connection_id', json.dumps(report))

    def test_parent_rebinding_is_rejected_even_if_revision_matches(self):
        self.db.execute('UPDATE ja_versions SET msg=? WHERE id=?', (self.second[0], self.first[1]))
        with self.assertRaises(sqlite3.DataError):
            self.archive.version(self.first[1])

    def test_latest_pointer_cannot_disclose_another_dialog_on_delete(self):
        self.db.execute('UPDATE ja_messages SET latest=? WHERE id=?', (self.second[1], self.first[0]))
        self.db.commit()
        with self.assertRaises(sqlite3.DataError):
            self.f.delete([1])
        self.assertEqual(self.db.execute('SELECT deleted FROM ja_messages WHERE id=?', (self.first[0],)).fetchone()[0], 0)
        self.assertEqual(self.f.queue(), [])
        self.assertEqual(audit_archive(self.archive)['issues']['LATEST_PARENT_MISMATCH'], 1)

    def test_swapped_observations_are_rejected_in_tombstones_and_exports(self):
        self.db.execute('UPDATE ja_messages SET observation=(SELECT observation FROM ja_messages WHERE id=?) WHERE id=?',
                        (self.second[0], self.first[0]))
        with self.assertRaises(sqlite3.DataError):
            self.archive.observation(self.first[0])
        with self.assertRaises(sqlite3.DataError):
            self.f.export()
        with self.assertRaises(sqlite3.DataError):
            self.archive.export_csv(self.archive.scope(11,22), 'abc', 1, self.f.now)

    def test_search_does_not_release_corrupt_content(self):
        self.f.store.search = ArchiveSearch(self.f.store, archive_tests.bot.notification, archive_tests.bot.format_time)
        self.db.execute('UPDATE ja_versions SET data=(SELECT data FROM ja_versions WHERE id=?) WHERE id=?',
                        (self.second[1], self.first[1]))
        self.db.commit()
        with self.assertRaises(sqlite3.DataError):
            self.f.dm('/search 22 synthetic')
        self.assertEqual(self.f.queue(), [])

    def test_wrong_expected_scope_or_message_is_rejected(self):
        with self.assertRaises(sqlite3.DataError):
            self.archive.version(self.first[1], scope=self.archive.scope(11,33))
        with self.assertRaises(sqlite3.DataError):
            self.archive.version(self.first[1], message=self.second[0])

    def test_latest_time_and_missing_latest_are_detected(self):
        self.db.execute('UPDATE ja_messages SET latest_at=latest_at+60 WHERE id=?', (self.first[0],))
        self.db.execute('UPDATE ja_messages SET latest=999999 WHERE id=?', (self.second[0],))
        self.assertEqual(audit_archive(self.archive)['issues'], {'LATEST_TIME_MISMATCH':1,'LATEST_VERSION_MISSING':1})

    def test_orphan_and_bounded_scan_are_never_reported_as_pass(self):
        self.db.execute('UPDATE ja_versions SET msg=999999 WHERE id=?', (self.first[1],))
        self.assertIn('ORPHAN_VERSION', audit_archive(self.archive)['issues'])
        self.db.rollback()
        report = audit_archive(self.archive, limit=1)
        self.assertFalse(report['complete'])
        self.assertEqual(report['status'], 'INCOMPLETE')

    def test_damaged_stored_media_cannot_fallback_to_telegram_file_id(self):
        self.f.message(3, photo=[{'file_id':'synthetic-file'}])
        version = self.db.execute('SELECT max(id) FROM ja_versions').fetchone()[0]
        raw = b'own synthetic attachment'
        self.db.execute("UPDATE ja_versions SET availability='stored',media=?,digest=?,suffix='bin' WHERE id=?",
                        (self.f.store.cipher.encrypt(raw), self.f.store.index(('ja_attachment',hashlib.sha256(raw).hexdigest())), version))
        self.assertEqual(audit_archive(self.archive,check_media=True)['status'], 'PASS')
        self.f.delete([3])
        job = self.db.execute('SELECT id FROM ja_queue WHERE version=?', (version,)).fetchone()[0]
        self.db.execute('UPDATE ja_versions SET digest=? WHERE id=?', (b'incorrect',version))
        self.assertEqual(self.archive.outgoing(job,{'chat_id':11,'photo':'synthetic-file'}), ('expired',None))
        self.assertEqual(audit_archive(self.archive,check_media=True)['status'], 'FAIL')

    def test_queue_cannot_reference_media_from_another_scope(self):
        self.f.message(4,chat=33,photo=[{'file_id':'synthetic-other-file'}])
        version=self.db.execute('SELECT max(id) FROM ja_versions').fetchone()[0]
        self.archive.queue_media(11,self.archive.scope(11,22),self.f.now+60,version,
                                 self.archive.version(version))
        job=self.db.execute('SELECT id FROM ja_queue WHERE version=?',(version,)).fetchone()[0]
        self.assertIn('QUEUE_SCOPE_MISMATCH',audit_archive(self.archive)['issues'])
        self.assertEqual(self.archive.outgoing(job,{'chat_id':11,'photo':'synthetic-other-file'}),('expired',None))

    def test_restricted_media_cannot_be_made_available_by_flipping_status(self):
        self.f.message(5,photo=[{'file_id':'synthetic-protected'}],has_protected_content=True)
        version=self.db.execute('SELECT max(id) FROM ja_versions').fetchone()[0]
        raw=b'synthetic protected substitute'
        self.db.execute("UPDATE ja_versions SET availability='stored',media=?,digest=? WHERE id=?",
                        (self.f.store.cipher.encrypt(raw),self.f.store.index(('ja_attachment',hashlib.sha256(raw).hexdigest())),version))
        with self.assertRaises(sqlite3.DataError):
            self.archive.open_media(version)

    def test_retention_and_revoke_remove_dependents(self):
        self.f.delete([1])
        with self.db:
            self.archive.revoke(11,22)
        report=audit_archive(self.archive)
        self.assertEqual(report['status'],'PASS')
        self.assertEqual(report['total_messages'],1)
        self.archive.cleanup(self.f.now+8*archive_tests.DAY)
        report=audit_archive(self.archive)
        self.assertEqual(report['status'],'PASS')
        self.assertEqual(report['total_versions'],0)

    def test_late_edit_does_not_replace_newer_materialized_version(self):
        sent=self.f.now
        self.f.message(1,kind='edited_business_message',date=sent,edit_date=sent+30,text='newer synthetic version')
        newest=self.db.execute('SELECT latest FROM ja_messages WHERE id=?',(self.first[0],)).fetchone()[0]
        self.f.message(1,kind='edited_business_message',date=sent,edit_date=sent+10,text='late older version')
        self.assertEqual(self.db.execute('SELECT latest FROM ja_messages WHERE id=?',(self.first[0],)).fetchone()[0],newest)
        self.assertEqual(audit_archive(self.archive)['status'],'PASS')

    def test_corrupt_ciphertext_errors_do_not_include_private_body(self):
        self.db.execute('UPDATE ja_versions SET data=? WHERE id=?',(b'invalid synthetic ciphertext',self.first[1]))
        with self.assertRaisesRegex(sqlite3.DataError,'^Archive version identity mismatch$'):
            self.archive.version(self.first[1])
        self.assertNotIn('ciphertext',json.dumps(audit_archive(self.archive)))

    def test_read_only_cli_sees_committed_wal_only(self):
        self.db.commit()
        self.db.execute('PRAGMA journal_mode=WAL')
        self.f.message(6,text='synthetic committed WAL record')
        self.db.execute('DELETE FROM ja_messages WHERE id=?',(self.first[0],))
        key=Path(self.f.tmp.name)/'wal.key';key.write_bytes(self.f.key)
        result=subprocess.run([sys.executable,'ops/check_archive_integrity.py','--database',str(self.f.path),
                               '--key-file',str(key)],capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(json.loads(result.stdout)['total_messages'],3)
        self.db.rollback()

    def test_delete_transaction_rolls_back_event_and_notification_together(self):
        trigger = '''CREATE TEMP TRIGGER simulate_queue_failure BEFORE INSERT ON queue
                     BEGIN SELECT RAISE(ABORT,'synthetic fault'); END'''
        self.db.execute(trigger)
        with self.assertRaises(sqlite3.IntegrityError):
            self.f.delete([1])
        self.assertEqual(self.db.execute('SELECT deleted FROM ja_messages WHERE id=?',(self.first[0],)).fetchone()[0],0)
        self.assertEqual(self.f.queue(), [])
        self.db.execute('DROP TRIGGER simulate_queue_failure')
        self.f.delete([1,1])
        self.assertEqual(len(self.f.queue()),1)
        self.f.delete([1])
        self.assertEqual(self.f.queue(),[])

    def test_read_only_cli_does_not_migrate_or_expose_content(self):
        self.db.commit()
        key = Path(self.f.tmp.name)/'audit.key'
        key.write_bytes(self.f.key)
        key.chmod(0o600)
        before = self.f.path.read_bytes()
        schema = self.db.execute('SELECT sql FROM sqlite_master ORDER BY name').fetchall()
        result = subprocess.run([sys.executable,'ops/check_archive_integrity.py','--database',str(self.f.path),
                                 '--key-file',str(key)],capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)
        report=json.loads(result.stdout)
        self.assertEqual(report['status'],'PASS')
        self.assertEqual(before,self.f.path.read_bytes())
        self.assertEqual(schema,self.db.execute('SELECT sql FROM sqlite_master ORDER BY name').fetchall())
        self.assertNotIn('synthetic',result.stdout)
        self.assertNotIn(str(key),result.stdout)
        key.write_bytes(b'not a key')
        result = subprocess.run([sys.executable,'ops/check_archive_integrity.py','--database',str(self.f.path),
                                 '--key-file',str(key)],capture_output=True,text=True)
        self.assertEqual(result.returncode,2)
        self.assertEqual(json.loads(result.stdout)['code'],'ARCHIVE_AUDIT_UNAVAILABLE')
        self.assertEqual(result.stderr,'')
