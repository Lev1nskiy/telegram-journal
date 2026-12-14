"""Локальное сравнение на размеченных записях людей и отдельном синтетическом корпусе."""
from pathlib import Path
import json,re,hashlib,sys,time,io
import numpy as np,pyarrow.parquet as pq,soundfile as sf
from tools.benchmark_cloud_asr import distance
import journal_nlp
from memory_multitask import clauses
def digest(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def tokens(s):return re.findall(r'[\w]+',s.casefold().replace('ё','е'))
def action(t):
    return any(journal_nlp.classify(c,'peer',mode='strict').decision in ('create','suggest') for c in clauses(t))
def score(rows):
    out={}
    for cat in ['all',*sorted({r['group'] for r in rows})]:
        samples=[r for r in rows if cat=='all' or r['group']==cat]
        ref=[tokens(r['ref']) for r in samples]; hyp=[tokens(r['hyp']) for r in samples]
        w=sum(map(len,ref)); err=sum(distance(a,b) for a,b in zip(ref,hyp))
        out[cat]=dict(n=len(samples),words=w,errors=err,wer=err/max(1,w),
          cer=sum(distance(''.join(a),''.join(b)) for a,b in zip(ref,hyp))/max(1,sum(len(''.join(a)) for a in ref)),
          lost_ne=sum('не' in a and 'не' not in b for a,b in zip(ref,hyp)),
          inserted_ne=sum('не' not in a and 'не' in b for a,b in zip(ref,hyp)),
          action_changed=sum(action(x['ref'])!=action(x['hyp']) for x in samples))
    return out
def humans():
    p=Path('test-00000-of-00001.parquet')
    assert digest(p)=='54fc11aba1118d0d39483d686928f85bcde1ee11db0664fd010b69670b94e9ec'
    sel=Path('sample.json')
    assert digest(sel)=='8f5e17880929716840aecc2277a1eadb329f3a67e0cb3c470b8f2516bcd305a4'
    sample=json.loads(sel.read_bytes())
    db=pq.ParquetFile(p)
    start=0
    for part in range(db.num_row_groups):
        batch=db.read_row_group(part,columns=['text','audio'])
        for idx in range(len(batch)):
            key=str(start+idx)
            if key not in sample:continue
            data=batch.column('audio')[idx].as_py()['bytes']
            y,sr=sf.read(io.BytesIO(data),dtype='float32')
            assert len(y.shape)==1 and sr==16000 and len(y)<sr*40
            yield key,sample[key],batch.column('text')[idx].as_py(),y
        start+=len(batch)
def synth():
    root=Path(journal_nlp.__file__).parent/'nlp/voice'
    for row in json.loads((root/'manifest.json').read_bytes()):
        p=root/row['file'];assert digest(p)==row['sha256']
        import imageio_ffmpeg,subprocess
        y=subprocess.check_output([imageio_ffmpeg.get_ffmpeg_exe(),'-nostdin','-v','error','-i',p,'-ac','1','-ar','16000','-f','f32le','-'])
        yield row['id'],'synthetic',row['reference'],np.frombuffer(y,dtype='<f4').copy()
def run(kind):
    import onnx_asr,onnxruntime
    opt=onnxruntime.SessionOptions();opt.intra_op_num_threads=3;opt.inter_op_num_threads=1
    model=onnx_asr.load_model('gigaam-v3-e2e-'+kind,path=Path.cwd(),quantization='int8',sess_options=opt,providers=['CPUExecutionProvider'])
    for title,items in [('human',humans()),('synth',synth())]:
        entries=[]
        for key,group,ref,y in items:
            t=time.perf_counter()
            hyp=model.recognize(y,sample_rate=16000)
            entries.append(dict(key=key,group=group,ref=ref,hyp=hyp,elapsed=time.perf_counter()-t))
        Path(title+'-'+kind+'-private.json').write_text(json.dumps(entries,ensure_ascii=False),encoding='utf8')
        metrics=score(entries)
        print(title,kind,metrics,flush=True)
        Path(title+'-'+kind+'.json').write_text(json.dumps(metrics,indent=2))
if __name__=='__main__':run(sys.argv[1])
