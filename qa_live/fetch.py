from pathlib import Path
import httpx,concurrent.futures,hashlib,time,sys,json
def load(url):
    return httpx.get(url,timeout=35,follow_redirects=True).raise_for_status().json()
def pull(p,folder,select):
    base='https://huggingface.co/'
    api=base+'api/'+p
    rev={'datasets/bonlime/golos-test':'ce3c06f0b17979a1d8295a1cbc73396b8e9b0040',
         'models/istupakov/gigaam-v3-onnx':'43e39974f390df55532fc2a82ff597fc96137c0a',
         'models/alphacep/vosk-model-small-ru':'4d68c4017bcfa44e2a79581f7933339e916a35da'}[p]
    tree=load(api+'/tree/'+rev+folder)
    for info in tree:
        if info['path'].split('/')[-1] not in select:continue
        remote=info['path'];out=Path(remote.split('/')[-1]);size=info['size']
        url=base+p.removeprefix('models/')+'/resolve/'+rev+'/'+remote
        print(remote,rev,flush=True)
        chunk=8*1024**2
        def get(start):
            end=min(start+chunk,size)-1
            q=Path(out.name+f'.part{start}')
            if q.exists() and q.stat().st_size==end-start+1:return
            for i in range(5):
                try:
                    r=httpx.get(url+'?download=true&part='+str(start)+'&try='+str(i),timeout=23,follow_redirects=True,headers={'Range':f'bytes={start}-{end}'} if size>chunk else {})
                    if r.status_code not in (200,206) or len(r.content)!=end-start+1 or (size>chunk and not r.headers.get('Content-Range','').startswith(f'bytes {start}-')):
                        print(r.status_code,r.headers.get('Content-Range',''),len(r.content),flush=True);raise ValueError()
                    q.write_bytes(r.content)
                    return
                except Exception as e:
                    print(start,type(e).__name__,flush=True);time.sleep(i*2+1)
            raise RuntimeError(start)
        if not out.exists():
            with concurrent.futures.ThreadPoolExecutor(5) as pool:list(pool.map(get,range(0,size,chunk)))
            with out.open('wb') as f:
                for start in range(0,size,chunk):
                    q=Path(out.name+f'.part{start}')
                    f.write(q.read_bytes());q.unlink()
        with out.open('rb') as f:digest=hashlib.file_digest(f,'sha256').hexdigest()
        assert size==out.stat().st_size
        if 'lfs' in info:assert digest==info['lfs']['oid']
        else:assert hashlib.sha1(f'blob {size}\0'.encode()+out.read_bytes()).hexdigest()==info['oid']
        print('VERIFIED',out,digest,flush=True)
if __name__=='__main__':
    with concurrent.futures.ThreadPoolExecutor(2) as p:
        a=p.submit(pull,'datasets/bonlime/golos-test','/farfield',['test-00000-of-00001.parquet'])
        b=p.submit(pull,'models/istupakov/gigaam-v3-onnx','',['config.json','v3_e2e_ctc.int8.onnx','v3_e2e_ctc_vocab.txt','v3_e2e_ctc.yaml'])
        a.result();b.result()
    pull('models/istupakov/gigaam-v3-onnx','',['v3_e2e_rnnt_encoder.int8.onnx','v3_e2e_rnnt_decoder.int8.onnx','v3_e2e_rnnt_joint.int8.onnx','v3_e2e_rnnt.yaml','v3_e2e_rnnt_vocab.txt'])
    pull('models/alphacep/vosk-model-small-ru','/am',['encoder.int8.onnx','decoder.int8.onnx','joiner.int8.onnx'])
    pull('models/alphacep/vosk-model-small-ru','/lang',['tokens.txt'])
