"""Дополнительный model comparison; код продукта frozen в cf62d2a, данные синтетические."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import re
import subprocess
import sys
import time
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from qa.research_search_250 import fetch,metrics
from qa.benchmark_search_250 import drain
from qa.search_fixture_250 import profile,message
from search_model import OnnxEncoder
from search_contracts import parse_query
from search_providers import HybridSearchProvider,LexicalSearchProvider

BASE='cf62d2a9de3f991c96009547a4741a3045543be4'


def typo(text):
    # Одна детерминированная потеря буквы; gold/source не меняется.
    match=re.search(r'[А-Яа-яЁё]{6,}',text)
    if not match:return text
    position=match.start()+len(match[0])//2
    return text[:position]+text[position+1:]


def main(args):
    record=json.loads((ROOT/f'docs/qa-250/model-{args.model}.json').read_text(encoding='utf-8'))
    spec={**record['model'],'threshold':record['threshold'],'semantic_rrf_weight':record['semantic_rrf_weight']}
    for name,item in spec['files'].items():fetch(item['url'],args.work/'model'/name,item['sha256'])
    encoder=OnnxEncoder(spec,args.work/'model')
    path=ROOT/'qa/search_conversation_250.json';data=json.loads(path.read_text(encoding='utf-8'))
    store,index=profile(args.work/'profile.sqlite3',encoder=encoder)
    for number,(text,_) in enumerate(data['cases'],1):message(store,number,text)
    built=drain(index);gold={str(n):{n} for n in range(1,len(data['cases'])+1)}
    result={};rankings={}
    for variant in ('original','one_character_typo'):
        transform=(lambda value:value) if variant=='original' else typo
        result[variant]={};rankings[variant]={}
        for mode in ('baseline','semantic','hybrid'):
            orders=[];negative=[];latency=[]
            queries=[transform(v[1]) for v in data['cases']]+[transform(v) for v in data['negative_queries']]
            for number,text in enumerate(queries):
                query=parse_query(11,('--'+mode+' ' if mode!='baseline' else '')+text,now=time.time())
                started=time.perf_counter()
                hits=([v['source']['version'] for v in LexicalSearchProvider(index).search(query)] if mode=='baseline' else
                      [v.source_version for v in HybridSearchProvider(index).search(query)])
                latency.append(time.perf_counter()-started)
                (orders if number<len(data['cases']) else negative).append(hits)
            result[variant][mode]={**metrics(orders,list(gold),gold),'negative_false_positive_rate':sum(bool(v) for v in negative)/len(negative),
                'mean_latency_seconds':sum(latency)/len(latency)}
            rankings[variant][mode]={'positive':orders,'negative':negative}
    code={name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in
        ('search_model.py','search_index.py','search_providers.py','search_contracts.py','deep_search.py')}
    for name,digest in code.items():
        frozen=subprocess.check_output(['git','-C',str(ROOT),'show',BASE+':'+name])
        assert hashlib.sha256(frozen).hexdigest()==digest
    report=dict(format=1,result='PASS',kind='additional measured small-domain comparison; no tuning or broad quality sign-off',
        research_commit=subprocess.check_output(['git','-C',str(ROOT),'rev-parse','HEAD'],text=True).strip(),product_base=BASE,
        product_source_sha256=code,input_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),provenance=data['provenance'],
        positive_queries=40,negative_queries=20,variants=['original','one_character_typo'],threshold_source='independent scientific dev; unchanged',
        model=spec,metrics=result,rankings=rankings,platform=platform.platform(),production='NOT_TOUCHED')
    store.db.close();args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_bytes((json.dumps(report,ensure_ascii=False,indent=2)+'\n').encode())
    print('DOMAIN_COMPARISON_RESULT '+json.dumps(report,ensure_ascii=False),flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--model',required=True,choices=('e5-small-int8','e5-small-fp32','e5-base-int8','minilm-int8'))
    p.add_argument('--work',type=Path,required=True);p.add_argument('--output',type=Path,required=True);main(p.parse_args())
