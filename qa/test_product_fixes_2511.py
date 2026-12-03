"""Смысловые контрасты: идиома, физический аргумент и явное напоминание."""
import unittest
from journal_nlp import classify
class MemoryFramesTest(unittest.TestCase):
    def test_joint_commitment_enters_memory_as_one_proposal(self):
        from qa.test_intelligent_memory import MemoryTest
        fixture=MemoryTest()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.send("Мы договорились вместе проверить смету завтра",mid=7)
        fixture.send("Мы договорились вместе проверить смету завтра",mid=7)
        tasks=fixture.tasks()
        self.assertEqual(len(tasks),1)
        self.assertEqual(tasks[0]["assignee"],"joint")
        self.assertEqual(tasks[0]["status"],"NEEDS_CONFIRMATION")

    def test_status_and_third_party_agreement_remain_inactive(self):
        for text in ("Они договорились собрать полку", "Мы не договорились пересчитать счета",
                     "Мы договорились отправить смету?", "Мы договорились вместе",
                     "Мы договорились с сервисом отдать прибор", "Мы договорились, но отменили встречу",
                     "Мы договорились купить в пятницу"):
            with self.subTest(text=text):
                self.assertNotIn(classify(text,"peer").decision,("create","suggest"))

    def test_full_pipeline_keeps_care_silent_and_literal_request_actionable(self):
        from qa.test_intelligent_memory import MemoryTest
        f=MemoryTest();f.setUp();self.addCleanup(f.doCleanups)
        for text in ('Выпусти пар','Сохраняй спокойствие','Сними розовые очки','Надень что-нибудь потеплее'):
            f.send(text)
        self.assertEqual(f.tasks(),[])
        f.send('Выпусти пар из котла')
        self.assertEqual(len(f.tasks()),1)
    def test_figurative_and_care_frames(self):
        for text in ('Надень что-нибудь потеплее','Сохраняй спокойствие','Держи хвост пистолетом','Выпусти пар','Ищи ветра в поле','Засунь свои советы подальше','Снимай розовые очки','Разуй глаза'):
            for role in ('owner','peer'):
                with self.subTest(text=text,role=role):self.assertEqual(classify(text,role).decision,'ignore')
    def test_physical_arguments_protect_real_tasks(self):
        for text in ('Выпусти пар из котла','Включи голову робота','Сними розовые очки с манекена','Держи хвост собаки при осмотре','Надень куртку на ребёнка','Сохрани спокойствие в названии файла'):
            with self.subTest(text=text):self.assertEqual(classify(text,'peer').decision,'create')
    def test_explicit_reminders_protect_intentionally_requested_care(self):
        for text in ('Напомни мне завтра сохранять спокойствие','Напомни мне надеть что-нибудь потеплее','Не забудь выпустить пар из котла'):
            with self.subTest(text=text):self.assertEqual(classify(text,'peer').decision,'create')

class PaddingContractTest(unittest.TestCase):
    def test_reranker_respects_declared_pad_token(self):
        import hashlib,tempfile
        from pathlib import Path
        from unittest.mock import patch,Mock
        from search_reranker import Reranker
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);spec={'files':{}}
            for name in ('model.onnx','tokenizer.json'):
                raw=b'synthetic fixture';(root/name).write_bytes(raw);spec['files'][name]=dict(size=len(raw),sha256=hashlib.sha256(raw).hexdigest())
            for config,expected in (({'pad_id':7},7),(None,1)):
                tok=Mock();tok.padding=config;tok.token_to_id.return_value=1
                with patch('tokenizers.Tokenizer.from_file',return_value=tok),patch('onnxruntime.InferenceSession',return_value=object()):Reranker(spec,root,protected=False).load()
                tok.enable_padding.assert_called_once_with(pad_id=expected)
