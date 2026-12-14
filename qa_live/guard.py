from human import *
import onnx_asr,onnxruntime
from collections import Counter
import itertools
def polarity(s):
    return tuple(x for x in tokens(s) if x in ('не','нет','нельзя','никогда','отмена','отбой','без'))
def guard(texts):
    # Ничего не дописывать в текст. При конфликте решений отказ от автоматического действия.
    if len({(polarity(s),action(s)) for s in texts})!=1:return None
    return texts[0]
def measure(rows):
    x=[r for r in rows if r['chosen'] is not None]
    return dict(n=len(rows),abstained=len(rows)-len(x),source_ne=sum('не' in tokens(r['ref']) for r in rows),original_lost=sum('не' in tokens(r['ref']) and 'не' not in tokens(r['hyp']) for r in rows),unflagged_loss=sum('не' in tokens(r['ref']) and 'не' not in tokens(r['chosen']) for r in x),unflagged_insert=sum('не' not in tokens(r['ref']) and 'не' in tokens(r['chosen']) for r in x),decision_changed=sum(action(r['ref'])!=action(r['chosen']) for r in x))
def holdout():
    db=pq.ParquetFile('test-00000-of-00001.parquet')
    vals=db.read(columns=['text']).column('text').to_pylist()
    known={vals[int(k)] for k in json.loads(Path('sample.json').read_bytes())}
    groups=[[],[]]
    for i in sorted(range(len(vals)),key=lambda i:hashlib.sha256(f'journal-confirm:{i}'.encode()).digest()):
        if vals[i] in known:continue
        known.add(vals[i]);groups[int('не' in tokens(vals[i]))].append(i)
    indexes=set(groups[0][:len(groups[1])]+groups[1])
    start=0
    for part in range(db.num_row_groups):
        batch=db.read_row_group(part,columns=['audio'])
        for idx in range(len(batch)):
            if start+idx not in indexes:continue
            y,sr=sf.read(io.BytesIO(batch.column('audio')[idx].as_py()['bytes']),dtype='float32')
            assert sr==16000
            yield str(start+idx),'holdout',vals[start+idx],y
        start+=len(batch)
def main():
    opt=onnxruntime.SessionOptions();opt.intra_op_num_threads=3;opt.inter_op_num_threads=1
    model=onnx_asr.load_model('gigaam-v3-e2e-rnnt',path=Path.cwd(),quantization='int8',sess_options=opt,providers=['CPUExecutionProvider'])
    summary={}
    for part,clips in [('human',humans()),('holdout',holdout()),('synth',synth())]:
        results=[]
        for key,group,ref,y in clips:
            texts=[]
            for speed in [1.,0.93,1.08]:
                buf=y if speed==1 else np.pad(np.interp(np.arange(0,len(y),speed),np.arange(len(y)),y).astype(np.float32),(2400,2400))
                texts.append(model.recognize(buf,sample_rate=16000))
            results.append(dict(key=key,group=group,ref=ref,hyp=texts[0],texts=texts,chosen=guard(texts)))
        summary[part]=measure(results)
        Path('guard-'+part+'-private.json').write_text(json.dumps(results,ensure_ascii=False),encoding='utf8')
        print(part,summary[part],flush=True)
    Path('guard.json').write_text(json.dumps(summary,indent=2))
if __name__=='__main__':main()
