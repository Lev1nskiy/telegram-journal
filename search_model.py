"""Закреплённые локальные ONNX-эмбеддинги; никаких сетевых запросов runtime."""
import hashlib
import json
import os
from pathlib import Path
import re
import threading


class ModelUnavailable(RuntimeError):
    """Безопасный reason code без текста запроса, путей профиля или секретов."""


def validate_registry(registry):
    if not isinstance(registry,dict) or registry.get('schema')!=1:
        raise ValueError('MODEL_REGISTRY_SCHEMA')
    models=registry.get('models')
    if not isinstance(models,dict) or not 1<=len(models)<=16 or registry.get('selected') not in models:
        raise ValueError('MODEL_REGISTRY_SELECTION')
    for name,spec in models.items():
        if (not isinstance(spec,dict) or spec.get('id')!=name or not re.fullmatch(r'[a-z0-9][a-z0-9_.-]{0,63}',name)
                or not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+',spec.get('repository',''))
                or not re.fullmatch(r'[0-9a-f]{40}',spec.get('revision',''))
                or spec.get('license') not in ('mit','apache-2.0')
                or spec.get('dimension') not in (312,384,768) or spec.get('pooling') not in ('cls','mean')
                or not 64<=spec.get('max_tokens',0)<=512):
            raise ValueError('MODEL_REGISTRY_METADATA')
        if set(spec.get('files',{}))!={'model.onnx','tokenizer.json'}:
            raise ValueError('MODEL_REGISTRY_FILES')
        for filename,record in spec['files'].items():
            if not re.fullmatch(r'[0-9a-f]{64}',record.get('sha256','')):
                raise ValueError('MODEL_REGISTRY_CHECKSUM')
            ceiling=(600 if filename=='model.onnx' else 32)*1024**2
            if not 0<record.get('size',0)<=ceiling:
                raise ValueError('MODEL_REGISTRY_BUDGET')
            prefix=f"https://huggingface.co/{spec['repository']}/resolve/{spec['revision']}/"
            if not record.get('url','').startswith(prefix) or '..' in record['url'][len(prefix):].split('/'):
                raise ValueError('MODEL_REGISTRY_SOURCE')
    return registry


def file_sha256(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def compatibility(spec):
    keys = ('id', 'revision', 'dimension', 'pooling', 'query_prefix', 'passage_prefix', 'max_tokens')
    value = {key: spec[key] for key in keys}
    value['files'] = {name: data['sha256'] for name, data in spec['files'].items()}
    value['ort_optimization'] = spec.get('ort_optimization','all')
    value['disable_prepacking'] = bool(spec.get('disable_prepacking',False))
    value['passage_projection'] = 'content-only-v2'
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


class OnnxEncoder:
    def __init__(self, spec, folder, *, threads=1, protected=False):
        self.spec, self.folder = spec, Path(folder)
        self.model_id = compatibility(spec)
        self.dimension = int(spec['dimension'])
        self.threads = max(1, min(int(threads), 2))
        self.protected=protected
        self.lock = threading.RLock()
        self.session = None
        self.failure = None

    def verify(self):
        if self.dimension not in (312, 384, 768):
            raise ModelUnavailable('MODEL_DIMENSION')
        for name in ('model.onnx', 'tokenizer.json'):
            record = self.spec['files'][name]
            path = self.folder / name
            if path.is_symlink() or not path.is_file():
                raise ModelUnavailable('MODEL_UNAVAILABLE')
            if self.protected:
                for entry in (*reversed(path.parents),path):
                    info=entry.lstat()
                    if entry.is_symlink() or info.st_uid!=0 or info.st_mode & 0o022:
                        raise ModelUnavailable('MODEL_PERMISSIONS')
            if path.stat().st_size != record['size'] or file_sha256(path) != record['sha256']:
                raise ModelUnavailable('MODEL_CHECKSUM')
        if self.spec['files']['model.onnx']['size'] > 600 * 1024**2:
            raise ModelUnavailable('MODEL_SIZE_BUDGET')

    def load(self):
        with self.lock:
            if self.session is not None:
                return
            try:
                self.verify()
                os.environ.setdefault('TOKENIZERS_PARALLELISM', 'false')
                import onnxruntime as ort
                from tokenizers import Tokenizer
                options = ort.SessionOptions()
                options.intra_op_num_threads = self.threads
                options.inter_op_num_threads = 1
                options.enable_cpu_mem_arena = False
                options.graph_optimization_level = {
                    'all':ort.GraphOptimizationLevel.ORT_ENABLE_ALL,
                    'basic':ort.GraphOptimizationLevel.ORT_ENABLE_BASIC,
                    'disabled':ort.GraphOptimizationLevel.ORT_DISABLE_ALL,
                }[self.spec.get('ort_optimization','all')]
                if self.spec.get('disable_prepacking'):
                    options.add_session_config_entry('session.disable_prepacking','1')
                options.log_severity_level = 3
                session = ort.InferenceSession(str(self.folder / 'model.onnx'),
                                              sess_options=options, providers=['CPUExecutionProvider'])
                if not {i.name for i in session.get_inputs()} <= {'input_ids', 'attention_mask', 'token_type_ids'}:
                    raise ModelUnavailable('MODEL_SIGNATURE')
                tokenizer = Tokenizer.from_file(str(self.folder / 'tokenizer.json'))
                tokenizer.enable_truncation(max_length=int(self.spec['max_tokens']))
                padding = tokenizer.get_padding() if hasattr(tokenizer, 'get_padding') else tokenizer.padding
                pad_id = (padding or {}).get('pad_id', tokenizer.token_to_id('[PAD]'))
                if pad_id is None:
                    pad_id = tokenizer.token_to_id('<pad>')
                if pad_id is None:
                    raise ModelUnavailable('TOKENIZER_PADDING')
                tokenizer.enable_padding(pad_id=pad_id)
                self.tokenizer, self.session = tokenizer, session
                self.failure = None
            except ModelUnavailable as exc:
                self.failure = str(exc)
                raise
            except Exception as exc:
                self.failure = 'MODEL_LOAD_' + type(exc).__name__.upper()
                raise ModelUnavailable(self.failure) from None

    def encode(self, texts, *, query=False, batch_size=8):
        import numpy as np
        if not texts:
            return np.empty((0, self.dimension), dtype=np.float32)
        if batch_size < 1 or batch_size > 32:
            raise ValueError('Batch outside budget')
        result = []
        with self.lock:
            self.load()
            prefix = self.spec['query_prefix'] if query else self.spec['passage_prefix']
            for start in range(0, len(texts), batch_size):
                batch = self.tokenizer.encode_batch([prefix + text for text in texts[start:start+batch_size]])
                inputs = {
                    'input_ids': np.asarray([v.ids for v in batch], dtype=np.int64),
                    'attention_mask': np.asarray([v.attention_mask for v in batch], dtype=np.int64),
                    'token_type_ids': np.asarray([v.type_ids for v in batch], dtype=np.int64),
                }
                try:
                    outputs = self.session.run(None, {i.name: inputs[i.name] for i in self.session.get_inputs()})
                except Exception as exc:
                    self.failure='MODEL_INFERENCE_'+type(exc).__name__.upper()
                    raise ModelUnavailable(self.failure) from None
                hidden = outputs[0]
                if hidden.ndim == 3:
                    if self.spec['pooling'] == 'cls':
                        vectors = hidden[:, 0]
                    else:
                        mask = inputs['attention_mask'][..., None]
                        vectors = (hidden * mask).sum(axis=1) / mask.sum(axis=1).clip(min=1)
                else:
                    vectors = hidden
                vectors = np.asarray(vectors, dtype=np.float32)
                if vectors.shape != (len(batch), self.dimension) or not np.isfinite(vectors).all():
                    raise ModelUnavailable('MODEL_OUTPUT')
                vectors /= np.linalg.norm(vectors, axis=1, keepdims=True).clip(min=1e-12)
                self.failure=None
                result.append(vectors)
        return np.concatenate(result)


_shared = None
_shared_lock = threading.Lock()


def default_encoder():
    global _shared
    with _shared_lock:
        if _shared is None:
            registry = validate_registry(json.loads(Path(__file__).with_name('search_models.json').read_text(encoding='utf-8')))
            spec = registry['models'][registry['selected']]
            folder = Path(os.environ.get('JOURNAL_SEARCH_MODEL_DIR', '/opt/journal-search-models')) / spec['id']
            _shared = OnnxEncoder(spec, folder,protected=True)
        return _shared
