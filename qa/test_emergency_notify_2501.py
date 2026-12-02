"""Аварийная утилита: только синтетические профили и HTTP, без реальных отправок."""
import contextlib
import os
import hashlib
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from cryptography.fernet import Fernet
import bot_22_experimental as bot
from broadcast_audience import profile_facts
from ops.emergency_notify import ReadStore,Ledger,send_one,secret

class EmergencyTest(unittest.TestCase):
    def test_readonly_profile_reuses_permissions_without_creating_schema_or_cursor(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'profile.sqlite3';key=Fernet.generate_key()
            a=bot.open_profile(path,key)
            with a.store.db:
                a.store.put(11,'owner')
                a.store.archive.access.remember({'id':'11','user':{'id':11},'user_chat_id':11,'is_enabled':True},time.time())
                a.store.put({'permission':'PRIVATE_INTERACTION','chat_id':11},'jb_private_channel',11)
                a.store.put([104,time.time()],'cursor')
            a.close();before=hashlib.sha256(path.read_bytes()).hexdigest()
            with contextlib.closing(ReadStore(path,key)) as store:
                facts=profile_facts(SimpleNamespace(store=store),'service',11)
                self.assertTrue(facts['eligible']);self.assertEqual(facts['private_chat_id'],11)
                self.assertEqual(store.get('cursor')[0],104)
                with self.assertRaises(sqlite3.OperationalError):store.db.execute('CREATE TABLE forbidden(value)')
            self.assertEqual(before,hashlib.sha256(path.read_bytes()).hexdigest())
            a=bot.open_profile(path,key)
            with a.store.db:a.store.put({'service':False},'broadcast_preferences',11)
            a.close()
            with contextlib.closing(ReadStore(path,key)) as store:
                self.assertEqual(profile_facts(SimpleNamespace(store=store),'service',11)['reason'],'NOTIFICATION_DISABLED')

    def test_unknown_delivery_and_crash_are_never_automatically_repeated(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'ledger.sqlite3';ledger=Ledger(path)
            self.assertTrue(ledger.claim('test','incident',11,'Сбой'))
            ledger.close();ledger=Ledger(path)
            self.assertEqual(ledger.report('test'),{'UNKNOWN_DELIVERY':1})
            self.assertFalse(ledger.claim('test','incident',11,'Сбой'))
            self.assertTrue(ledger.claim('test','recovery',11,'Восстановлено'))
            ledger.finish('test','recovery',11,'API_ACCEPTED',200)
            self.assertFalse(ledger.claim('test','recovery',11,'Восстановлено'))
            with self.assertRaisesRegex(ValueError,'CONTENT_CONFLICT'):ledger.claim('test','incident',11,'Другой текст')
            ledger.close()

    def test_api_acceptance_is_separate_from_unknown_or_rejection(self):
        client=Mock()
        client.post.return_value=SimpleNamespace(status_code=200,json=lambda:{'ok':True,'result':{'message_id':1}})
        self.assertEqual(send_one(client,'SYNTHETIC',11,'Сбой'),('API_ACCEPTED',200))
        self.assertEqual(client.post.call_args.kwargs['json']['chat_id'],11)
        self.assertTrue(client.post.call_args.args[0].endswith('/sendMessage'))
        client.post.side_effect=TimeoutError('secret URL must never be printed')
        self.assertEqual(send_one(client,'SYNTHETIC',11,'Сбой'),('UNKNOWN_DELIVERY',None))
        client.post.side_effect=None
        for code,state in ((429,'RATE_LIMITED'),(403,'BOT_BLOCKED'),(400,'REJECTED'),(503,'UNKNOWN_DELIVERY')):
            client.post.return_value=SimpleNamespace(status_code=code,json=lambda c=code:{'ok':False,'error_code':c})
            self.assertEqual(send_one(client,'SYNTHETIC',11,'Сбой'),(state,code))

    @unittest.skipUnless(hasattr(os,'getuid'),'Проверка POSIX прав выполняется на Linux')
    def test_legacy_key_requires_private_parent_and_token_requires_private_file(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);keys=root/'.telegram-journal-keys';keys.mkdir(mode=0o700)
            key=keys/'99.key';key.write_bytes(b'synthetic');key.chmod(0o644)
            self.assertEqual(secret(key,os.getuid()),b'synthetic')
            keys.chmod(0o755)
            with self.assertRaisesRegex(ValueError,'UNSAFE_CREDENTIAL'):secret(key,os.getuid())
            keys.chmod(0o700);key.chmod(0o666)
            with self.assertRaisesRegex(ValueError,'UNSAFE_CREDENTIAL'):secret(key,os.getuid())
            token=root/'.bot-token';token.write_bytes(b'synthetic');token.chmod(0o644)
            with self.assertRaisesRegex(ValueError,'UNSAFE_CREDENTIAL'):secret(token,os.getuid())
            token.chmod(0o600);self.assertEqual(secret(token,os.getuid()),b'synthetic')
