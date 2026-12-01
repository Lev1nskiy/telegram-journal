"""Bounded exact/morphological/fuzzy ranking; no plaintext archive index."""
import re
from functools import lru_cache
from rapidfuzz.distance import DamerauLevenshtein


@lru_cache(maxsize=4096)
def forms(word):
    from journal_nlp import morphology
    if len(word)>64:return frozenset((word,))
    variants=morphology(word)
    return frozenset([word]+[v[0] for v in variants if v[-1]>=0.15])


def tokens(text):
    return re.findall(r'[а-яa-z0-9_]+',text)[:768]


def rank(query, raw, folded, mode='hybrid'):
    """Lower is better. All query terms must match; fuzzy never matches short words."""
    from archive_search import normalize
    q=normalize(query);terms=q.split()
    if not terms:return None
    if re.search(r"(?<!\w)"+re.escape(query)+r"(?!\w)",raw):return (0,0)
    if q in folded or all(t in folded for t in terms):return (1,0)
    if mode=='exact':return None
    # A mistyped keyboard layout is a query variant, never a stored archive index.
    latin='qwertyuiop[]asdfghjkl;\'zxcvbnm,.'
    cyrillic='йцукенгшщзхъфывапролджэячсмитьбю'
    if re.search(r'[a-z]',q) and not re.search(r'[а-я]',q):
        corrected=q.translate(str.maketrans(latin,cyrillic))
        if corrected!=q:
            value=rank(corrected,raw,folded,mode='layout')
            if value is not None:return (3,value[1]+1)
    requested=list(dict.fromkeys(tokens(q)))
    if not requested or len(requested)>16:return None
    words=set(tokens(folded));lemmas=set().union(*(forms(w) for w in words)) if words else set()
    missing=[w for w in requested if not forms(w)&lemmas]
    if len(requested)>1 and len(''.join(requested))<=32:
        # Accidental spaces inside a single word. Never turn an unmatched phrase
        # into an OR query: only an entire joined token is accepted.
        joined=''.join(requested)
        if joined in words or forms(joined)&lemmas:return (3,1)
    if not missing:return (2,0)
    penalty=0
    for word in missing:
        if len(word)<4:return None
        cutoff=2 if len(word)>=9 else 1
        choices=[w for w in words if abs(len(w)-len(word))<=cutoff]
        distance=min((DamerauLevenshtein.distance(word,w,score_cutoff=cutoff) for w in choices),default=cutoff+1)
        if distance>cutoff or distance/max(1,len(word))>(0.25 if len(word)==4 else 0.2):return None
        penalty+=distance
    return (3,penalty)
