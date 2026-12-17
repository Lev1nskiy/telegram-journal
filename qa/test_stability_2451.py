"""Automatic core behavior and technical regression, no activation/consent commands."""
import asyncio
from dataclasses import replace
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import httpx
import bot_22_experimental as bot
from journal_commands import COMMANDS
from memory_multitask import clauses
from ops.preflight_2451 import check
from qa import test_intelligent_memory as mf
from qa import test_voice_intelligence as vf
from voice_asr import GroqASRProvider,ASRError


class AutomaticCoreTest(unittest.TestCase):
    def setUp(self):
        self.f=mf.MemoryTest('test_undated_request_owner_commitment_and_peer_delegation')
        self.f.setUp();self.addCleanup(self.f.doCleanups)
        with self.f.store.db:
            self.f.store.forget('memory_enabled',11,22)
            self.f.store.put(True,'memory_optout',11,22) # historical module toggle is not a current switch
        self.f.clear()

    def test_auto_text_without_marker_or_old_toggle_then_restart(self):
        self.f.send('Проверь рабочий сервер')
        self.assertEqual(len(self.f.tasks()),1)
        self.f.account.close();self.f.open()
        self.f.send('Забери посылку из пункта выдачи',mid=20)
        self.assertEqual(len(self.f.tasks()),2)
        self.assertIsNone(self.f.store.get('memory_enabled',11,22))

    def test_archive_access_revocation_still_wins_over_permanent_core(self):
        self.f.send('Проверь сервер')
        self.f.command('/archive_delete 22')
        self.f.send('Купи продукты на завтра')
        self.assertEqual(self.f.tasks(),[])
        self.assertEqual(self.f.store.archive.policy(11,22)['mode'],'blocked')

    def test_separate_actions_have_no_shared_invented_deadline(self):
        self.f.send('Отправлю документы и завтра оплачу интернет',sender=11)
        tasks=self.f.tasks()
        self.assertEqual(len(tasks),2)
        self.assertEqual(sum(i.get('due') is None for i in tasks),1)
        self.f.send('Отправлю документы и завтра оплачу интернет',sender=11,mid=1)
        self.assertEqual(len(self.f.tasks()),2)
        self.f.send('',kind='deleted_business_messages',message_ids=[1])
        self.assertEqual(self.f.tasks(),[])

    def test_conjunction_does_not_escape_hypothesis_or_split_objects(self):
        for phrase in ('Если отправлю договор и оплачу счёт','Если сможем, закажем билеты и оплатим гостиницу',
                       'Купи хлеб и молоко','Я обещаю отправить документы и позвонить'):
            self.assertEqual(len(clauses(phrase)),1)
        self.f.send('Если отправлю договор и оплачу счёт',sender=11)
        self.assertEqual(self.f.tasks(),[])

    def test_required_negative_classes_stay_silent_in_runtime_handlers(self):
        for i,text in enumerate(('Весь вечер снег сыплет у дома','Сейчас будем обедать',
                'Нам бы когда-нибудь так же повезло','Поужинайте спокойно и отдохните',
                'Понемногу стараемся','В этом окне надо каждый раз вводить код','Фиг знает, ещё подумаю'),1):
            self.f.send(text,mid=100+i)
        self.assertEqual(self.f.tasks(),[])
        self.assertEqual(self.f.jobs(),[])

    def test_habitual_infinitive_does_not_become_owner_or_peer_task(self):
        for sender in (11,22):
            for i,text in enumerate(('Каждое утро необходимо открывать это приложение',
                                     'Каждую неделю нужно заполнять эту форму'),1):
                self.f.send(text,sender=sender,mid=sender*100+i)
        self.assertEqual(self.f.tasks(),[])
        self.assertEqual(self.f.jobs(),[])

    def test_ambiguous_adjective_noun_is_valid_concrete_deliverable(self):
        self.f.send('Я завтра отправлю накладную',sender=11)
        self.assertEqual(len(self.f.tasks()),1)
        self.assertEqual(self.f.tasks()[0]['assignee'],'owner')

    def test_command_menu_does_not_require_module_toggles(self):
        names={c.name for c in COMMANDS}
        self.assertFalse(names & {'memory_on','memory_off','voice_on','voice_off'})
        self.assertTrue({'start','voice_status','tasks','tasks_clear','reminders'} <= names)
        self.assertNotIn('memory_mode', names)
        self.f.command('/start')
        self.assertFalse(any(p.get('reply_markup') for _,p in self.f.jobs()))


class AutomaticVoiceTest(unittest.TestCase):
    def setUp(self):
        self.f=vf.VoiceProfileTest('test_success_same_memory_source_and_dedup')
        self.f.setUp();self.f.prepare();self.addCleanup(self.f.doCleanups)
        with self.f.store.db:
            for key in ('memory_enabled','voice_owner','voice_peer'):self.f.store.forget(key,11,22)
        self.f.clear()

    def test_both_authors_without_any_module_permit_and_restart(self):
        for mid,sender in ((1,11),(2,22)):
            self.f.voice_event(mid=mid,sender=sender)
            self.assertIsNotNone(self.f.claim())
        self.f.account.close();self.f.open()
        self.f.voice=self.f.store.voice;self.f.voice.config=replace(vf.config(),verified_at=self.f.now)
        self.f.voice_event(mid=3)
        self.assertIsNotNone(self.f.claim())

    def test_disconnect_and_archive_delete_cancel_or_restrict(self):
        self.f.voice_event();key,data,_=self.f.claim()
        self.f.command('/archive_delete 22')
        self.assertFalse(self.f.voice.complete(key,data,'Купи продукты','GOOD',self.f.now))
        self.assertEqual(self.f.tasks(),[])
        self.f.voice_event(mid=3)
        self.assertIsNone(self.f.claim())

    def test_missing_sender_and_invalid_shapes_do_not_crash_or_enqueue(self):
        for sender in (None,{},'invalid',{'id':True}):
            m={'chat':{'id':22},'from':sender,'message_id':1,'date':self.f.now,'business_connection_id':'abc'}
            self.assertFalse(self.f.voice.allowed(m,self.f.now))

    def test_first_live_voice_may_arrive_after_its_telegram_send_time(self):
        self.f.voice_event(mid=5,date=self.f.now-1)
        self.assertIsNotNone(self.f.claim())
        self.assertEqual(self.f.store.get('voice_processing_epoch_2451',11),self.f.now-1)

    def test_optional_file_size_still_uses_bounded_download_lane(self):
        self.f.send(None,mid=5,voice={'file_id':'synthetic','duration':5})
        self.assertIsNotNone(self.f.claim())

    def test_old_archive_audio_not_imported_but_durable_queue_survives(self):
        with self.f.store.db:
            self.f.store.put(self.f.now,'voice_processing_epoch_2451',11)
        self.f.voice_event(mid=5,date=self.f.now-30)
        self.assertIsNone(self.f.claim())
        self.f.voice_event(mid=6)
        self.assertIsNotNone(self.f.claim())

    def test_provider_attestation_policy_review_does_not_affect_text_memory(self):
        self.f.voice.config=replace(vf.config(),attestation_policy=1)
        self.f.voice_event()
        self.assertIsNone(self.f.claim())
        self.f.send('Не мог бы ты отправить договор?')
        self.assertEqual(len(self.f.tasks()),1)
        # Event-driven policy v2: a long-lived owner confirmation is not expired by age.
        self.f.voice.config=replace(vf.config(),verified_at=self.f.now-365*86400)
        self.f.voice_event(mid=7)
        self.assertIsNotNone(self.f.claim())


class ProviderFailureMatrix(unittest.IsolatedAsyncioTestCase):
    async def test_all_http_failure_classes_are_sanitized(self):
        for status,code in ((400,'REJECTED'),(401,'CREDENTIALS'),(403,'CREDENTIALS'),(413,'REJECTED'),
                            (429,'QUOTA'),(500,'TEMPORARY'),(502,'TEMPORARY'),(503,'TEMPORARY')):
            async def handler(request,status=status):return httpx.Response(status,text='private provider payload')
            provider=GroqASRProvider('fixture-placeholder',vf.config(),httpx.MockTransport(handler))
            try:
                with self.subTest(status=status):
                    with self.assertRaises(ASRError) as error:await provider.transcribe(vf.AUDIO)
                    self.assertEqual(error.exception.code,code)
                    self.assertNotIn('private',str(error.exception))
            finally:await provider.close()

    async def test_connection_reset_is_a_bounded_temporary_error(self):
        async def handler(request):raise httpx.ReadError('private endpoint',request=request)
        provider=GroqASRProvider('fixture-placeholder',vf.config(),httpx.MockTransport(handler))
        try:
            with self.assertRaises(ASRError) as error:await provider.transcribe(vf.AUDIO)
            self.assertIn(error.exception.code,('TEMPORARY','NETWORK'))
            self.assertNotIn('private',str(error.exception))
        finally:await provider.close()


class ReleaseResourceTest(unittest.TestCase):
    def test_no_space_fails_before_application_change(self):
        with tempfile.TemporaryDirectory() as f:
            root=Path(f);(root/'payload').write_bytes(b'fixture')
            with patch('ops.preflight_2451.shutil.disk_usage',return_value=type('Space',(),{'free':1})()):
                with self.assertRaises(ValueError):check(root,root,root)
            self.assertEqual((root/'payload').read_bytes(),b'fixture')

    def test_release_baseline_is_exact_installed_2511_and_runtime_is_independent(self):
        root=Path(__file__).resolve().parents[1]
        shell=(root/'ops/install_candidate.sh').read_text()
        self.assertIn('runtime=/opt/journal-runtime-2.5.2',shell)
        self.assertIn('baseline_2_5_1_1.sha256',shell)
        self.assertNotIn('baseline_2_4_5_2.sha256',shell)
        self.assertNotIn('baseline_2_4_4.sha256',shell)
        self.assertIn('prepare_rollback_2511.py',shell)
        self.assertIn('d657f9832db406037db7f5b0130f4a9e967584d2',shell)
        self.assertIn('phase=recovery',shell)
        self.assertIn('phase=migration',shell)
        self.assertIn('flock -n 9',shell)
