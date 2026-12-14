from human import *
from guard import holdout
from actions import evaluate
import sherpa_onnx
for method in ('greedy_search','modified_beam_search'):
    model=sherpa_onnx.OfflineRecognizer.from_transducer(encoder='encoder.int8.onnx',
        decoder='decoder.int8.onnx',joiner='joiner.int8.onnx',tokens='tokens.txt',
        num_threads=3,sample_rate=16000,decoding_method=method)
    for title,items in [('human',humans()),('holdout',holdout()),('synth',synth())]:
        rows=[]
        for key,group,ref,y in items:
            stream=model.create_stream()
            stream.accept_waveform(16000,y)
            model.decode_stream(stream)
            rows.append(dict(key=key,group=group,ref=ref,hyp=stream.result.text.strip()))
        tag=title+'-zipformer-'+method
        Path(tag+'-private.json').write_text(json.dumps(rows,ensure_ascii=False),encoding='utf8')
        metrics=score(rows)
        if title=='synth':metrics['actions']=evaluate(rows)
        print(tag,metrics['all'],metrics.get('actions'),flush=True)
        Path(tag+'.json').write_text(json.dumps(metrics,indent=2))
