"""Ограниченный ONNX cross-encoder. Загрузка весов только отдельным установщиком."""
import json,math,threading
from pathlib import Path
from search_model import ModelUnavailable,file_sha256
_lock=threading.Lock();_instance=None;_disabled=False

class Reranker:
    def __init__(self,spec,folder,protected=True):
        self.spec=spec;self.folder=Path(folder);self.protected=protected;self.session=None;self.lock=threading.Lock()
    def load(self):
        if self.session is not None:return
        with self.lock:
            if self.session is not None:return
            for name,record in self.spec['files'].items():
                path=self.folder/name
                if self.protected:
                    from ops.search_model_assets import trusted
                    trusted(path)
                if path.is_symlink() or path.stat().st_size!=record['size'] or file_sha256(path)!=record['sha256']:raise ModelUnavailable('RERANKER_INTEGRITY')
            import onnxruntime as ort
            from tokenizers import Tokenizer
            options=ort.SessionOptions();options.intra_op_num_threads=1;options.inter_op_num_threads=1;options.enable_cpu_mem_arena=False
            self.tokenizer=Tokenizer.from_file(str(self.folder/'tokenizer.json'));self.tokenizer.enable_truncation(max_length=192)
            padding=self.tokenizer.padding or {};pad=padding.get('pad_id')
            if pad is None:pad=self.tokenizer.token_to_id('<pad>')
            if pad is None:pad=self.tokenizer.token_to_id('[PAD]')
            if pad is None:raise ModelUnavailable('RERANKER_PADDING')
            self.tokenizer.enable_padding(pad_id=pad)
            self.session=ort.InferenceSession(str(self.folder/'model.onnx'),sess_options=options,providers=['CPUExecutionProvider'])
    def scores(self,query,texts):
        if len(texts)>50 or len(query)>200 or any(len(v)>4096 for v in texts):raise ModelUnavailable('RERANKER_BUDGET')
        if not texts:return []
        self.load()
        import numpy as np
        with self.lock:
            encoded=self.tokenizer.encode_batch([(query,v) for v in texts])
            values=dict(input_ids=np.array([v.ids for v in encoded],dtype=np.int64),attention_mask=np.array([v.attention_mask for v in encoded],dtype=np.int64),token_type_ids=np.array([v.type_ids for v in encoded],dtype=np.int64))
            try:output=self.session.run(None,{v.name:values[v.name] for v in self.session.get_inputs()})[0]
            except Exception:raise ModelUnavailable('RERANKER_INFERENCE') from None
        scores=[float(v) for v in output.reshape(-1)]
        if len(scores)!=len(texts) or not all(math.isfinite(v) for v in scores):raise ModelUnavailable('RERANKER_OUTPUT')
        return scores

def shared():
    global _instance,_disabled
    with _lock:
        if _disabled:return None
        if _instance is not None:return _instance
        try:
            path=Path(__file__).with_name('search_rerankers.json');registry=json.loads(path.read_bytes())
            selected=registry.get('selected')
            if selected is None:return None
            spec=registry['models'][selected]
            if spec.get('status')!='VALIDATED' or type(spec.get('threshold')) not in (int,float):return None
            _instance=Reranker(spec,Path('/opt/journal-search-reranker-2.5.1.1')/selected)
            _instance.load();return _instance
        except (OSError,ValueError,KeyError,TypeError,ImportError,RuntimeError):
            _disabled=True;return None
