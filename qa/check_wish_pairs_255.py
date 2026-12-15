"""Запуск из исходной директории с аргументом пути к модели E5."""
from pathlib import Path
import numpy as np
import sys,time,json,os
sys.path.insert(0,os.getcwd())
from morning_wishes import DAY, DAWN, wish
from search_model import OnnxEncoder
e=OnnxEncoder(json.loads(Path('search_models.json').read_bytes())['models']['e5-small-int8'],Path(sys.argv[1]))
n=len(DAY)*len(DAWN)
start=time.monotonic()
vec=e.encode([wish(i) for i in range(n)],batch_size=16)
best=-1
pairs=[]
for i in range(0,n,128):
    sim=vec[i:i+128]@vec.T
    sim[np.arange(len(sim)),np.arange(i,i+len(sim))]=0
    best=max(best,float(sim.max()))
    pairs.extend((i+int(a),int(b)) for a,b in zip(*np.where(sim>=.99)) if i+a<b)
print(json.dumps(dict(model=e.spec['id'],count=n,comparisons=n*(n-1)//2,max_cosine=best,
                     similar_pairs=len(pairs),threshold=.99,sample=pairs[:12],seconds=time.monotonic()-start),indent=2))
if pairs: raise SystemExit(1)
