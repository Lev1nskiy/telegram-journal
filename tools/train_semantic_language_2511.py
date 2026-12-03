"""Небольшая обучаемая head поверх закреплённого E5: только offline synthetic.

Тестирует обобщение по смыслу, а не лишь n-gram. Runtime-активация отдельная.
"""
import argparse,hashlib,json,random,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import numpy as np
from sklearn.linear_model import LogisticRegression
from search_model import OnnxEncoder

def metrics(gold,pred):
    tp=int(sum(gold&pred));fp=int(sum(~gold&pred));fn=int(sum(gold&~pred));p=tp/max(1,tp+fp);r=tp/max(1,tp+fn)
    return dict(precision=p,recall=r,f1=2*p*r/max(1e-15,p+r),tp=tp,fp=fp,fn=fn)
def main():
    p=argparse.ArgumentParser();p.add_argument('--assets',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    spec=json.loads((ROOT/'search_models.json').read_bytes());spec=spec['models'][spec['selected']];encoder=OnnxEncoder(spec,a.assets)
    rows=[json.loads(v) for v in (ROOT/'nlp/v4/conversational-v4.jsonl').read_text(encoding='utf-8').splitlines()]
    old=[json.loads(v) for v in (ROOT/'nlp/v3/dataset-v3.jsonl').read_text(encoding='utf-8').splitlines()];old=[v for v in old if v['split']=='train' and not v.get('context_dependency')];random.Random(2511).shuffle(old);old=old[:6000]
    # В кеш попадают только авторские публичные сценарии, не содержимое архивов.
    texts=sorted({v['text'] for v in old+rows});cache=a.output.parent/'semantic-embeddings.npz';a.output.parent.mkdir(exist_ok=True,parents=True)
    corpus_hash=hashlib.sha256(json.dumps(texts,ensure_ascii=False).encode()).hexdigest();start=time.monotonic()
    if cache.exists():
        data=np.load(cache,allow_pickle=False)
        if str(data['corpus_hash'])!=corpus_hash or str(data['model_id'])!=encoder.model_id:raise ValueError('CACHE_MISMATCH')
        matrix=data['vectors']
    else:
        batches=[]
        for begin in range(0,len(texts),32):
            batches.append(encoder.encode(texts[begin:begin+32],batch_size=32))
            if begin%512==0:print(f'Эмбеддинги {begin}/{len(texts)}',flush=True)
        matrix=np.concatenate(batches);np.savez_compressed(cache,vectors=matrix,corpus_hash=corpus_hash,model_id=encoder.model_id)
    index={text:i for i,text in enumerate(texts)}
    def features(current):
        values=matrix[[index[v['text']] for v in current]];peer=np.array([v['role']=='peer' for v in current])[:,None]
        return np.concatenate([values*peer,values*~peer],axis=1)
    train=old+[v for v in rows if v['split']=='train'];validation=[v for v in rows if v['split']=='validation'];test=[v for v in rows if v['split']=='test']
    model=LogisticRegression(C=10,max_iter=500,class_weight='balanced',random_state=2511);model.fit(features(train),[v['label']=='positive' for v in train],sample_weight=np.array([1]*len(old)+[4]*(len(train)-len(old))))
    valgold=np.array([v['label']=='positive' for v in validation]);prob=model.predict_proba(features(validation))[:,1];grid=[]
    for cutoff in (.1,.2,.3,.4,.5,.6,.7,.8,.9):grid.append(dict(threshold=cutoff,**metrics(valgold,prob>=cutoff)))
    good=[v for v in grid if v['precision']>=.95];selected=max(good,key=lambda v:v['recall']) if good else max(grid,key=lambda v:v['f1']);cutoff=selected['threshold']
    tg=np.array([v['label']=='positive' for v in test]);pred=model.predict_proba(features(test))[:,1];result=metrics(tg,pred>=cutoff)
    report=dict(format=1,encoder=spec,encoder_model_id=encoder.model_id,corpus_sha256=corpus_hash,seed=2511,train_rows=len(train),validation_rows=len(validation),test_rows=len(test),seconds=time.monotonic()-start,grid=grid,selected=selected,test=result,activation='NOT_SELECTED',independent_human_audit=False)
    a.output.write_bytes((json.dumps(report,ensure_ascii=False,indent=2)+'\n').encode())
    artifact=dict(format=1,encoder_model_id=encoder.model_id,weights=model.coef_[0].tolist(),bias=float(model.intercept_[0]),threshold=cutoff,selected=False)
    a.output.with_name('semantic-head-candidate.json').write_bytes((json.dumps(artifact,indent=2)+'\n').encode());print(json.dumps({k:report[k] for k in ('selected','test','seconds')}),flush=True)
if __name__=='__main__':main()
