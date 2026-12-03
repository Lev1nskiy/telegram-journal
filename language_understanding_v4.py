"""Малый локальный классификатор разговорных кандидатов; не источник полномочий.

Никаких сетевых вызовов, обучения на переписке, записи текста или pickle.
Явное напоминание/подтверждение проверяется вызывающим детерминированным слоем.
"""
import gzip,hashlib,json,threading
from pathlib import Path
_lock=threading.Lock();_loaded=False;_model=None

def model():
    global _loaded,_model
    with _lock:
        if _loaded:return _model
        _loaded=True
        try:
            from journal_classifier import IntentModel
            folder=Path(__file__).resolve().parent/'nlp/v4'
            raw=(folder/'conversation-v4.json.gz').read_bytes()
            meta=json.loads((folder/'conversation-v4-metadata.json').read_bytes())
            sha=hashlib.sha256(raw).hexdigest()
            if len(raw)>4*1024**2 or sha!=meta['model_sha256'] or sha!=(folder/'conversation-v4.sha256').read_text().strip():raise ValueError('MODEL_INTEGRITY')
            with gzip.GzipFile(fileobj=__import__('io').BytesIO(raw)) as stream:data=stream.read(16*1024**2+1)
            if len(data)>16*1024**2:raise ValueError('MODEL_SIZE')
            threshold=float(meta['threshold'])
            if not .8<=threshold<=.99:raise ValueError('MODEL_THRESHOLD')
            candidate=IntentModel(json.loads(data))
            if candidate.classes!=['negative','positive']:raise ValueError('MODEL_CLASSES')
            _model=candidate,threshold
        except (OSError,ValueError,KeyError,TypeError,EOFError):
            # Не расширяет разрешения и не останавливает основной Memory pipeline.
            _model=None
        return _model

def non_actionable(text,role):
    value=model()
    if value is None or len(text)>1200:return False
    from journal_nlp import normalize
    candidate,threshold=value
    label,score=candidate.predict(normalize(text),role)
    return (score if label=='negative' else 1-score)>=threshold
