"""Подмена поставки/реестра модели должна давать безопасный отказ до ONNX."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from search_model import validate_registry,OnnxEncoder,ModelUnavailable,compatibility

ROOT=Path(__file__).resolve().parents[1]


class ModelTrustTest(unittest.TestCase):
    def setUp(self):self.registry=json.loads((ROOT/'search_models.json').read_text(encoding='utf-8'))

    def test_registry_rejects_unpinned_unlicensed_or_redirected_assets(self):
        for key,value in (('revision','main'),('license','unknown'),('repository','../other'),('id','../../model')):
            data=copy.deepcopy(self.registry);data['models'][data['selected']][key]=value
            with self.subTest(key=key),self.assertRaises(ValueError):validate_registry(data)
        data=copy.deepcopy(self.registry)
        data['models'][data['selected']]['files']['model.onnx']['url']='https://example.invalid/model.onnx'
        with self.assertRaises(ValueError):validate_registry(data)

    def test_registry_rejects_extra_files_and_resource_overflow(self):
        for size in (-1,0,601*1024**2):
            data=copy.deepcopy(self.registry);data['models'][data['selected']]['files']['model.onnx']['size']=size
            with self.subTest(size=size),self.assertRaises(ValueError):validate_registry(data)
        data=copy.deepcopy(self.registry);data['models'][data['selected']]['files']['remote.py']={}
        with self.assertRaises(ValueError):validate_registry(data)

    def test_corrupt_local_weight_is_rejected_before_backend_import(self):
        spec=copy.deepcopy(self.registry['models'][self.registry['selected']])
        with tempfile.TemporaryDirectory() as folder:
            for name in spec['files']:
                payload=b'synthetic original '+name.encode();(Path(folder)/name).write_bytes(payload)
                spec['files'][name].update(size=len(payload),sha256=hashlib.sha256(payload).hexdigest())
            encoder=OnnxEncoder(spec,folder);encoder.verify()
            (Path(folder)/'model.onnx').write_bytes(b'x'*spec['files']['model.onnx']['size'])
            with self.assertRaisesRegex(ModelUnavailable,'^MODEL_CHECKSUM$'):encoder.verify()
            self.assertIsNone(encoder.session)

    def test_tokenizer_and_embedding_contract_changes_invalidate_compatibility(self):
        spec=self.registry['models'][self.registry['selected']];previous=compatibility(spec)
        for key,value in (('pooling','cls'),('query_prefix','different: '),('max_tokens',128),('revision','f'*40)):
            changed=copy.deepcopy(spec);changed[key]=value
            with self.subTest(key=key):self.assertNotEqual(previous,compatibility(changed))
        changed=copy.deepcopy(spec);changed['files']['tokenizer.json']['sha256']='a'*64
        self.assertNotEqual(previous,compatibility(changed))
