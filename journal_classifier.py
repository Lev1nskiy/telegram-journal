"""Bounded, read-only TF-IDF/logistic inference from checksummed JSON, no pickle."""

from pathlib import Path
from collections import Counter
import gzip
import hashlib
import json
import math
import re
import threading

_MODEL = None
_LOCK = threading.Lock()
_DISABLED = False


class IntentModel:
    def __init__(self, artifact):
        if artifact.get("format") != 1 or artifact.get("morph_features"):
            raise ValueError("Unsupported model")
        self.feature_kind = artifact.get("feature_kind", "baseline")
        if self.feature_kind not in ("baseline", "role_morph_v3"):
            raise ValueError("Unsupported feature kind")
        self.classes = artifact["classes"]
        self.weights = artifact["coef"]
        self.bias = artifact["intercept"]
        self.vectors = artifact["vectorizers"]
        size = sum(len(v["idf"]) for v in self.vectors)
        if (
            size > 20000
            or not 2 <= len(self.classes) <= 32
            or len(self.weights) != len(self.classes)
        ):
            raise ValueError("Model bounds")
        if len(self.bias) != len(self.classes) or any(
            len(w) != size for w in self.weights
        ):
            raise ValueError("Model shape")
        if not all(math.isfinite(float(x)) for w in self.weights for x in w):
            raise ValueError("Invalid weights")
        for v in self.vectors:
            if v["analyzer"] not in ("word", "char") or len(v["vocabulary"]) != len(
                v["idf"]
            ):
                raise ValueError("Invalid vectorizer")
            if sorted(v["vocabulary"].values()) != list(range(len(v["idf"]))):
                raise ValueError("Invalid vocabulary")
            low, high = v["ngram_range"]
            if not 1 <= low <= high <= 5:
                raise ValueError("Invalid ngrams")
            if not all(math.isfinite(float(x)) and x > 0 for x in v["idf"]):
                raise ValueError("Invalid IDF")

    def predict(self, text, role):
        source = (role + " " + text + " ").lower()
        if self.feature_kind == "role_morph_v3":
            from nlp_features_v3 import feature_text
            source = feature_text(text,role)
        features = {}
        offset = 0
        for v in self.vectors:
            if v["analyzer"] == "word":
                tokens = re.findall(r"\b\w\w+\b", source)
            else:
                tokens = re.sub(r"\s\s+", " ", source)
            counts = Counter()
            for n in range(v["ngram_range"][0], v["ngram_range"][1] + 1):
                for i in range(len(tokens) - n + 1):
                    term = (
                        " ".join(tokens[i : i + n])
                        if v["analyzer"] == "word"
                        else tokens[i : i + n]
                    )
                    index = v["vocabulary"].get(term)
                    if index is not None:
                        counts[index] += 1
            values = {i: count * v["idf"][i] for i, count in counts.items()}
            norm = math.sqrt(sum(x * x for x in values.values())) or 1
            features.update({offset + i: x / norm for i, x in values.items()})
            offset += len(v["idf"])
        scores = [
            bias + sum(weights[i] * x for i, x in features.items())
            for weights, bias in zip(self.weights, self.bias)
        ]
        best = max(range(len(scores)), key=scores.__getitem__)
        m = max(scores)
        rank = math.exp(scores[best] - m) / sum(math.exp(s - m) for s in scores)
        return self.classes[best], rank


def model():
    global _MODEL, _DISABLED
    with _LOCK:
        if _DISABLED:
            return None
        if _MODEL is None:
            try:
                folder = Path(__file__).resolve().parent / "nlp"
                raw = (folder / "intent-v1.json.gz").read_bytes()
                if (
                    len(raw) > 4 * 1024**2
                    or hashlib.sha256(raw).hexdigest()
                    != (folder / "model-v1.sha256").read_text().strip()
                ):
                    raise ValueError("Checksum")
                with gzip.open(folder / "intent-v1.json.gz", "rb") as stream:
                    data = stream.read(16 * 1024**2 + 1)
                if len(data) > 16 * 1024**2:
                    raise ValueError("Oversize")
                _MODEL = IntentModel(json.loads(data))
            except (OSError, ValueError, KeyError, TypeError):
                _DISABLED = True
                print("memory: classifier_unavailable_using_morphology", flush=True)
        return _MODEL

_ACTION_MODEL = None
_ACTION_DISABLED = False
_ACTION_LOCK = threading.Lock()


def actionability_model():
    """V3 may veto a learned suggestion; it never grants admission past semantic rules."""
    global _ACTION_MODEL, _ACTION_DISABLED
    with _ACTION_LOCK:
        if _ACTION_DISABLED:return None
        if _ACTION_MODEL is None:
            try:
                folder=Path(__file__).resolve().parent/'nlp/v3'
                raw=(folder/'actionability-v3.json.gz').read_bytes()
                digest=hashlib.sha256(raw).hexdigest()
                metadata=json.loads((folder/'actionability-v3-threshold.json').read_text())
                if len(raw)>4*1024**2 or digest!=(folder/'actionability-v3.sha256').read_text().strip() or metadata['model_sha256']!=digest:
                    raise ValueError('Checksum')
                with gzip.open(folder/'actionability-v3.json.gz','rb') as stream:data=stream.read(16*1024**2+1)
                if len(data)>16*1024**2:raise ValueError('Oversize')
                threshold=float(metadata['threshold'])
                if not 0.5<=threshold<=0.99:raise ValueError('Threshold')
                parsed=IntentModel(json.loads(data))
                if parsed.classes!=['negative','positive']:raise ValueError('Classes')
                _ACTION_MODEL=(parsed,threshold)
            except (OSError,ValueError,KeyError,TypeError):
                _ACTION_DISABLED=True
                print('memory: v3_suggestion_guard_unavailable',flush=True)
        return _ACTION_MODEL
