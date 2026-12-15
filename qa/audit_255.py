"""Воспроизводимые измерения без учётных данных. Не является Live QA."""
import argparse
import asyncio
import json
from pathlib import Path
import re
import sys
import time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from morning_wishes import DAWN,DAY,wish
from story_schedule import interval,Pacer
from voice_intelligence import summarize
from search_model import OnnxEncoder
import search_model


def voice():
    examples=[
        ('Завтра привези документы к Саше.',['документы','Завтра','Саше']),
        ('Блин, ну, короче, я уже сходил в банк. Я уже сходил в банк.',['банк']),
        ('Сначала напиши Антону. Потом забери посылку. До 17:20 проверь смету.',['Антону','посылку','17:20']),
        ('В пятницу, наверно. Погоди, я не уверен.',['не уверен','пятницу']),
        ('Мы договорились на субботу. Точнее, в воскресенье после обеда.',['субботу','воскресенье']),
        ('Не перечисляй деньги в фонд. Сначала позвони мне.',['Не перечисляй','позвони']),
        ('Если получится, наверное, возьму с собой зонт.',['Если получится']),
        (' '.join('А ещё я видел '+w+'.' for w in ['трамвай','мельницу','причал','дом','маяк','скалу','пляж','парк','фонтан','пруд'])+' Важно, поезд отправляется в 19:45.',['19:45']),
        ('По поводу того, что мы вчера обсуждали… В общем, я…',['обсуждали']),
        ('Сегодня не будет поставки. Менеджер уже ответил.',['не будет']),
        ('Выслать фото? Или оставить до вечера?',['фото','вечера']),
        ('Слушай, не забудь квитанцию. Оплату перенесли на март.',['не забудь','март'])]
    failed=[]
    for i,(text,required) in enumerate(examples):
        out=summarize(text)
        if not all(token in out for token in required) or any(row.split(' — ',1)[1] not in text for row in out.splitlines() if ' — ' in row):
            failed.append(i)
    return dict(transcripts=len(examples),failed=failed,real_audio=False)


async def rate():
    pacer=Pacer()
    starts=[]
    async def worker():
        for _ in range(8):
            await pacer.acquire()
            starts.append(time.monotonic())
    await asyncio.gather(worker(),worker())
    peak=max(sum(0<=t-s<1 for t in starts) for s in starts)
    assert peak<=2
    scale=[]
    for n in (1,10,50,100,500):
        delay=interval(dict(calls=7,active=3),n,0,0)
        scale.append(dict(users=n,seconds=delay,rpc_per_sec=round(7*n/delay,4)))
    t=time.process_time()
    for i in range(100000):
        interval(dict(calls=7,active=3,quiet=i%4),100,12,2.4)
    return dict(operations=100000,cpu_sec=time.process_time()-t,peak=peak,
                mean_saturated=(len(starts)-1)/(starts[-1]-starts[0]),model=scale,live=False)


def book(encoder):
    import numpy as np
    normalize=lambda s:' '.join(re.findall(r'\w+',s.casefold().replace('ё','е')))
    keys={normalize(wish(i)) for i in range(len(DAWN)*len(DAY))}
    assert len(keys)==len(DAWN)*len(DAY)>=10000
    maxima=[]
    for group in (DAWN,DAY):
        terms=[set(normalize(s).split()) for s in group]
        assert all(len(a^b)>2 for i,a in enumerate(terms) for b in terms[:i])
        vectors=encoder.encode(group)
        maxima.append(float(np.max(vectors@vectors.T-np.eye(len(group)))))
    # Повтор пары определяется совпадением обеих смысловых частей.
    assert max(maxima)<.95
    return dict(unique_pairs=len(keys),distinct_phrases=len(DAWN)+len(DAY),max_cosines=maxima)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument("model",type=Path)
    parser.add_argument("--replay",type=Path)
    args=parser.parse_args()
    spec=json.loads(Path('search_models.json').read_bytes())['models']['e5-small-int8']
    search_model._shared=OnnxEncoder(spec,args.model)
    report=dict(wishes=book(search_model._shared),summary=voice(),scheduler=asyncio.run(rate()))
    if args.replay:
        old=json.loads(args.replay.read_bytes())
        assert 'synthetic fixtures' in old['source']
        rows=old['cases']
        out={c['id']:summarize(c['raw'],c['quality']) for c in rows}
        assert 'шум' in out['noise'] and 'неуверенно' in out['silence']
        report['asr_replay']=dict(records=len(out),fresh_audio=False,
            noise_guard=True,silence_guard=True,negation_preserved='не ' in out['negation'].lower())
    print(json.dumps(report,indent=2))
    sys.exit(bool(report['summary']['failed']))
