import asyncio
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from cryptography.fernet import Fernet
import bot_22_experimental as bot
from journal_runtime import Runtime, Metrics
from ops.check_health import check
from ops.check_inbox import check as check_inbox
from ops.release_files import atomic_copy


class RecoveryTest(unittest.IsolatedAsyncioTestCase):
    async def test_actual_process_death_after_durable_ingest_recovers(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            key = Fernet.generate_key()
            (root/'key').write_bytes(key)
            code = '''
import os,sys
from pathlib import Path
import bot_22_experimental as bot
from journal_runtime import Runtime, Metrics
class API: metrics=Metrics()
root=Path(sys.argv[1])
r=Runtime(bot,root/'journal-99.sqlite3',(root/'key').read_bytes(),99,API())
r.ingest([{'update_id':101,'message':{'chat':{'type':'private','id':11},'from':{'id':11},'text':'/version'}}])
os._exit(17)
'''
            result = subprocess.run([sys.executable,'-c',code,str(root)],cwd=Path(__file__).resolve().parents[1])
            self.assertEqual(result.returncode,17)
            with self.assertRaises(SystemExit):
                check_inbox(root)
            from qa.test_concurrency import FakeAPI
            api = FakeAPI()
            with patch.object(bot,'key_for',return_value=Fernet.generate_key()):
                r = Runtime(bot,root/'journal-99.sqlite3',key,99,api)
                self.assertEqual(r.central.get('cursor')[0],102)
                self.assertEqual(r.db.execute('SELECT count(*) FROM jr_inbox').fetchone()[0],1)
                task = asyncio.create_task(r.run())
                for _ in range(300):
                    if api.sent:
                        break
                    await asyncio.sleep(.01)
                r.stopping.set()
                await task
                self.assertEqual(len(api.sent),1)
                self.assertIn(bot.VERSION,api.sent[0][2]['text'])
            check_inbox(root)

    async def test_committed_profile_with_unfinished_inbox_deduplicates(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            key=Fernet.generate_key()
            with sqlite3.connect(root/'journal-99.sqlite3') as db:
                store=bot.Store(db,key)
                with db: store.put(11,'owner')
            from qa.test_concurrency import FakeAPI,direct
            r=Runtime(bot,root/'journal-99.sqlite3',key,99,FakeAPI())
            update=direct(101,11,'/version')
            r.ingest([update])
            await r.work(11,r.apply,update,time.time(),None)
            await r.work(11,r.apply,update,time.time(),None)
            count=await r.work(11,lambda a:a.store.db.execute('SELECT count(*) FROM queue').fetchone()[0])
            self.assertEqual(count,1)
            r.stopping.set()
            await r.run()


class DeploymentSecurityTest(unittest.TestCase):
    def test_atomic_copy_does_not_follow_replaced_parent_symlink(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder); outside=root/'outside';outside.mkdir()
            (root/'payload').write_text('safe')
            (root/'link').symlink_to(outside)
            with self.assertRaises(OSError):
                atomic_copy(root/'payload',root/'link'/'target')
            self.assertFalse((outside/'target').exists())

    def test_public_code_remains_readable_with_installers_private_umask(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);source=root/'source';source.write_text('public code')
            previous=os.umask(0o077)
            try:
                atomic_copy(source,root/'new'/'nested'/'public.py')
            finally:
                os.umask(previous)
            self.assertEqual((root/'new').stat().st_mode & 0o777,0o755)
            self.assertEqual((root/'new'/'nested'/'public.py').stat().st_mode & 0o777,0o644)

    def test_health_never_reports_stale_or_internal_fault_as_healthy(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'health.json'
            self.assertEqual(check(path,100),1)
            value=dict(format=1,at=100,heartbeat=100,healthy=True,external_api_stale=False)
            path.write_text(json.dumps(value));self.assertEqual(check(path,100),0)
            self.assertEqual(check(path,150),1)
            value['external_api_stale']=True
            path.write_text(json.dumps(value));self.assertEqual(check(path,100),2)
            value['healthy']=False
            path.write_text(json.dumps(value));self.assertEqual(check(path,100),1)

    def test_privileged_health_reader_rejects_symlinks_and_oversized_input(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);target=root/'target';target.write_text('x'*20000)
            self.assertEqual(check(target),1)
            link=root/'link';link.symlink_to(target)
            self.assertEqual(check(link),1)

    def test_installer_fails_closed_for_unprivileged_execution(self):
        if os.geteuid()==0:
            self.skipTest('This guard test requires an unprivileged caller')
        path=Path(__file__).resolve().parents[1]/'ops/install_candidate.sh'
        result=subprocess.run(['/bin/bash',str(path),'age1synthetic'],capture_output=True,text=True)
        self.assertNotEqual(result.returncode,0)
        self.assertIn('protected copy',result.stderr)
