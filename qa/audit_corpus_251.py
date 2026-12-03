"""Воспроизводимый аудит сходства; не заменяет независимую семантическую разметку."""
import argparse,hashlib,json,re,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]


def shingles(row):
    text=' '.join(v['text'] for v in row['messages']).casefold().replace('ё','е')
    words=re.findall(r'[а-яa-z0-9]+',text)
    return set(zip(words,words[1:])) or set((v,) for v in words)


def main():
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    records=[];hashes={}
    for source in sorted((ROOT/'qa/corpus251').glob('nlp-*.jsonl')):
        hashes[source.name]=hashlib.sha256(source.read_bytes()).hexdigest()
        records.extend(json.loads(v) for v in source.read_text(encoding='utf-8').splitlines())
    items=[shingles(v) for v in records];pairs=[];exact=0
    for i,left in enumerate(records):
        for j in range(i+1,len(records)):
            right=records[j]
            if left['split']==right['split']:continue
            a1,b1=items[i],items[j];similarity=len(a1&b1)/max(1,len(a1|b1))
            if similarity>=.85:
                exact+=similarity==1
                pairs.append(dict(left=left['id'],right=right['id'],splits=[left['split'],right['split']],bigram_jaccard=similarity))
    report=dict(format=1,result='FAIL' if pairs else 'NOT VERIFIED',meaning='Автоматический лексический аудит, не независимая семантическая экспертиза',
        records=len(records),cross_split_near_pairs=len(pairs),normalized_exact_pairs=exact,threshold=.85,
        examples=pairs[:50],independent_semantic_labels='NOT VERIFIED',semantic_near_duplicates='NOT VERIFIED',sha256=hashes,
        action='Не активировать LLM; если найдены совпадения, подготовить новый независимый корпус и новый sealed holdout без подгонки текущего.')
    a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_bytes((json.dumps(report,ensure_ascii=False,indent=2)+'\n').encode())
    print(json.dumps({k:v for k,v in report.items() if k not in ('examples','sha256')},ensure_ascii=False))
    raise SystemExit(bool(pairs))


if __name__=='__main__':main()
