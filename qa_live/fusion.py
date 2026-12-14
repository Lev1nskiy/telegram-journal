"""Проверка межмодельного расхождения. Не изменяет исходные ответы и не создаёт задач."""
from guard import polarity,measure
from human import *
def read(name):return json.loads(Path(name+'-private.json').read_bytes())
def compare(main,second):
    result=[]
    for a,b in zip(main,second,strict=True):
        assert a['key']==b['key'] and a['ref']==b['ref']
        agreed=polarity(a['hyp'])==polarity(b['hyp'])
        result.append(dict(a,chosen=a['hyp'] if agreed else None))
    v=measure(result)
    v['flagged_lost']=v['original_lost']-v['unflagged_loss']
    return v
if __name__=='__main__':
    out={}
    for part in ('human','holdout'):
        primary=read('guard-'+part)
        out[part+'_rnnt']=score(primary)['all']
        for aux in ('zipformer-greedy_search','zipformer-modified_beam_search',('whisper' if part=='human' else 'turbo')):
            secondary=read(part+'-'+aux)
            out[part+'_'+aux]=compare(primary,secondary)
    Path('fusion.json').write_text(json.dumps(out,indent=2))
    print(out)
