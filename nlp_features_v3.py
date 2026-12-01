"""Training/inference feature parity for candidate V3 models; bounded local analysis."""
import re


def feature_text(text,role):
    from journal_nlp import normalize,morphology
    from memory_pragmatics import exclusion
    t=normalize(text);words=re.findall(r'[а-яa-z]+',t)[:120];features=[]
    for word in words:
        v=morphology(word)
        if v:
            p=v[0]
            features.extend((role+'_lemma_'+p[0],role+'_tag_'+'_'.join(str(x or 'none') for x in p[1:6])))
    features.append('role_'+role)
    if 'напомни' in words or 'напомните' in words:features.append('explicit_reminder')
    if not any((v:=morphology(w)) and v[0][1] in ('VERB','INFN') for w in words):features.append('no_verbal_action')
    if exclusion(t):features.append('pragmatic_exclusion')
    if re.search(r'[«»"]|\b(?:цитирую|например|он написал|в фильме)\b',t):features.append('quoted_speech')
    if re.search(r'\b(?:может|наверное|возможно|если|хз|не обещаю|как-нибудь|когда-нибудь)\b',t):features.append('uncertain_intention')
    return (role+' '+t+' '+' '.join(features)+' ').lower()
