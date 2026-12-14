from human import *
import subprocess, tempfile, zipfile
import os
base=Path(os.environ['JOURNAL_WHISPER_DIR']).resolve()
model=base/'ggml-base-q5_1.bin'
assert digest(model)=='422f1ae452ade6f30a004d7e5c6a43195e4433bc370bf23fac9cc591f01a8898'
bin=base/'backend/Release/whisper-cli.exe'
assert digest(base/'whisper-bin-x64.zip')=='b07ea0b1b4115a38e1a7b07debf581f0b77d999925f8acb8f39d322b0ba0a822'
with zipfile.ZipFile(base/'whisper-bin-x64.zip') as z:assert bin.read_bytes()==z.read('Release/whisper-cli.exe')
rows=[]
with tempfile.TemporaryDirectory() as d:
    p=Path(d)/'audio.wav'
    for key,group,ref,y in humans():
        t=time.perf_counter()
        sf.write(p,y,16000,subtype='PCM_16')
        out=Path(d)/'transcript'
        subprocess.run([bin,'-m',model,'-l','ru','-t','4','-ng','-nt','-otxt','-of',out,'-f',p],capture_output=True,timeout=100,check=True)
        text=out.with_suffix('.txt').read_text(encoding='utf8').strip()
        out.with_suffix('.txt').unlink()
        rows.append(dict(key=key,group=group,ref=ref,hyp=text,elapsed=time.perf_counter()-t))
        Path('whisper-progress.txt').write_text(str(len(rows)))
assert len(rows)==64
Path('human-whisper-private.json').write_text(json.dumps(rows,ensure_ascii=False),encoding='utf8')
Path('human-whisper.json').write_text(json.dumps(score(rows),indent=2))
print(score(rows)['all'])
