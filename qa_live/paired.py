"""Сравнение правил на речевых парах. Код не подключён к Telegram."""
from pathlib import Path
import json,re,subprocess
import numpy as np
from actions import normalize,morphology,classify,clauses,evaluate
from voice_normalize import normalize_transcript
import sys
name='validation' if '--validation' in sys.argv else 'paired'
CASES=json.loads(Path(__file__).with_name(name+'.json').read_bytes())

def lemma(w):
    result=morphology(normalize(w))
    return result[0][0] if result else w
def treatment(text,combine=True):
    text=normalize_transcript(text)
    # Отрицание времени допускается только при однозначном контрасте двух разных дней.
    day=r'(сегодня|завтра|послезавтра)'
    # Неопределённое отрицательное дополнение без указания предмета или действия.
    if re.fullmatch(r'(?:пожалуйста,?\s+)?не\s+забудь(?:те)?\s+(?:ничего|никого|ни\s+о\s+чём)[.!?]*',text,re.I):
        return []
    prefix=re.fullmatch(r'не\s+'+day+r',?\s+а\s+'+day+r',?\s+([^,;.!?]+)[.!?]?',text,re.I)
    if prefix and prefix[1].lower()!=prefix[2].lower() and not re.search(r'\b(?:не|ни|нет|нельзя|если|сегодня|завтра|послезавтра)\b',prefix[3],re.I):
        text=prefix[2]+' '+prefix[3]
    m=re.fullmatch(r'([^,;.!?]+?)\s+'+day+r',?\s+(?:а|но)\s+не\s+'+day+r'[.!?]?',text,re.I)
    if m and m[2].lower()!=m[3].lower() and not re.search(r'\b(?:не|ни|нет|нельзя|если|сегодня|завтра|послезавтра)\b',m[1],re.I):
        text=m[1]+' '+m[2]
    items=clauses(text)
    if not combine:return items
    if len(items)!=2 or not re.fullmatch(r'[\w -]+\s+и\s+[\w -]+[.!]?',text,re.I):return items
    a,b=items
    if not a.split() or not b.split():return items
    if re.search(r'\b(?:не|нет|ни|если|когда|потом|затем)\b',text,re.I):return items
    if re.search(r'\b(?:сегодня|завтра|послезавтра|утром|вечером|через|до|после)\b|\d',a,re.I):return items
    if lemma(a.split()[0]) in {'проверить','сверить','осмотреть'} and lemma(b.split()[0]) in {'исправить','обновить','пополнить','скорректировать'}:
        return [text]
    return items

def analyse(rows,fn):
    tp=fp=miss=neg=bad=0; mismatches=[]
    for i,((_,targets),text) in enumerate(zip(CASES,rows,strict=True)):
        predicted=[]
        for part in fn(text):
            d=classify(part,'peer',mode='strict')
            if d.decision in ('create','suggest'):
                predicted.append({lemma(w) for w in re.findall('[а-яё]+',normalize(part))})
        used=set()
        for target in targets:
            for j,words in enumerate(predicted):
                if j not in used and set(target.split())<=words:
                    used.add(j);break
        tp+=len(used);fp+=len(predicted)-len(used);miss+=len(targets)-len(used)
        if not targets:neg+=1;bad+=bool(predicted)
        if len(used)!=len(targets) or len(used)!=len(predicted):mismatches.append(i)
    return dict(tp=tp,fp=fp,fn=miss,precision=tp/max(1,tp+fp),recall=tp/max(1,tp+miss),fpr=bad/neg,failed_rows=mismatches)
def recognize():
    import onnx_asr,onnxruntime,imageio_ffmpeg
    options=onnxruntime.SessionOptions();options.intra_op_num_threads=3;options.inter_op_num_threads=1
    model=onnx_asr.load_model('gigaam-v3-e2e-rnnt',path=Path.cwd(),quantization='int8',sess_options=options,providers=['CPUExecutionProvider'])
    for i in range(len(CASES)):
        data=subprocess.check_output([imageio_ffmpeg.get_ffmpeg_exe(),'-nostdin','-v','error','-i',f'paired-audio/{i}.wav','-ac','1','-ar','16000','-f','f32le','-'])
        yield model.recognize(np.frombuffer(data,dtype='<f4').copy(),sample_rate=16000)
if __name__=='__main__':
    data={'reference':[x[0] for x in CASES],'rnnt':list(recognize())}
    result={k:{'current':analyse(rows,clauses),'experiment':analyse(rows,treatment),'no_merge':analyse(rows,lambda t:treatment(t,False))} for k,rows in data.items()}
    Path(name+'-private.json').write_text(json.dumps(data,ensure_ascii=False),encoding='utf8')
    Path(name+'-results.json').write_text(json.dumps(result,indent=2))
    print(result)
