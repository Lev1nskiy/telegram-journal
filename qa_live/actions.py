"""Метрики действий по разметке и правилам tools/benchmark_cloud_asr.py."""
from human import *
from journal_nlp import normalize,morphology,classify
from voice_normalize import normalize_transcript
def evaluate(rows):
    gold=json.loads((Path(journal_nlp.__file__).parent/'nlp/voice/manifest.json').read_bytes())
    tp=fp=fn=negs=false_cases=correct=0
    for case,x in zip(gold,rows,strict=True):
        assert x['key']==case['id']
        actions=case.get('expected_action_lemmas',[])
        predicted=[]
        for clause in clauses(normalize_transcript(x['hyp'])):
            d=classify(clause,case['role'],mode='strict')
            if d.decision in ('create','suggest'):
                predicted.append(({p[0][0] for w in re.findall('[а-я]+',normalize(clause)) if (p:=morphology(w))},d.assignee))
        used=set()
        for labels in actions:
            for i,(lemmas,owner) in enumerate(predicted):
                if i not in used and set(labels)<=lemmas:
                    used.add(i)
                    correct+=owner==case.get('expected_assignee','owner')
                    break
        tp+=len(used);fp+=len(predicted)-len(used);fn+=len(actions)-len(used)
        if not case['expected_tasks']:
            negs+=1;false_cases+=bool(predicted)
    return dict(tp=tp,fp=fp,fn=fn,precision=tp/max(1,tp+fp),recall=tp/max(1,tp+fn),fpr=false_cases/negs,correct_assignees=correct)
if __name__=='__main__':
    out={}
    for m in ['ctc','rnnt']:
        rows=json.loads(Path('synth-'+m+'-private.json').read_bytes())
        out[m]=evaluate(rows)
    out['reference']=evaluate([dict(r,hyp=r['ref']) for r in rows])
    assert out['reference']['tp']==11
    print(out)
    Path('actions.json').write_text(json.dumps(out,indent=2))
