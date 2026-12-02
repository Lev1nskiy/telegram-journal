"""Разговорный smoke через реальные source auth, шифрование, очередь и providers."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from qa.benchmark_search_250 import model,drain
from qa.search_fixture_250 import profile,message
from qa.research_search_250 import metrics
from search_contracts import parse_query
from search_providers import HybridSearchProvider,LexicalSearchProvider


def main(args):
    path=ROOT/'qa/search_conversation_250.json';data=json.loads(path.read_text(encoding='utf-8'))
    encoder=model(args.work/'model');store,index=profile(args.work/'quality.sqlite3',encoder=encoder)
    for n,(text,_) in enumerate(data['cases'],1):message(store,n,text)
    drain(index)
    relevant={str(n):{n} for n in range(1,len(data['cases'])+1)}
    result={};answers={}
    for mode in ('baseline','semantic','hybrid'):
        orders=[];negative=[];timings=[]
        for n,text in enumerate([v[1] for v in data['cases']]+data['negative_queries']):
            query=parse_query(11,('--'+mode+' ' if mode!='baseline' else '')+text,now=time.time())
            start=time.perf_counter()
            if mode=='baseline':hits=[v['source']['version'] for v in LexicalSearchProvider(index).search(query)]
            else:hits=[v.source_version for v in HybridSearchProvider(index).search(query)]
            timings.append(time.perf_counter()-start)
            if n<len(data['cases']):orders.append(hits)
            else:negative.append(hits)
        result[mode]=dict(metrics(orders,list(relevant),relevant),negative_false_positive_rate=sum(bool(v) for v in negative)/len(negative),mean_latency=sum(timings)/len(timings))
        answers[mode]=dict(positive=orders,negative=negative)
    report=dict(format=1,result='PASS',kind='measured domain smoke, no acceptance threshold tuning',positive_queries=len(data['cases']),negative_queries=len(data['negative_queries']),
        corpus_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),provenance=data['provenance'],metrics=result,ranked_source_versions=answers,
        source_commit=subprocess.check_output(['git','-C',str(ROOT),'rev-parse','HEAD'],text=True).strip(),model=encoder.spec,production='NOT_TOUCHED')
    store.db.close();args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_bytes((json.dumps(report,ensure_ascii=False,indent=2)+'\n').encode())
    print('QUALITY_RESULT '+json.dumps(report,ensure_ascii=False),flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--work',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    main(p.parse_args())
