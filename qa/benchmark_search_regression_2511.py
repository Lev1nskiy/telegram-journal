"""Real E5/SQLite: проекция источника и excerpt; не semantic quality gate."""
import argparse,json,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from qa.benchmark_search_250 import model
from qa.search_fixture_250 import profile,message,drain
from search_providers import HybridSearchProvider
from search_contracts import parse_query

def main():
    p=argparse.ArgumentParser();p.add_argument('--work',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args();started=time.monotonic();encoder=model(a.work/'e5');encoder.load();store,index=profile(encoder=encoder);now=int(time.time());checks={}
    def search(query):return HybridSearchProvider(index).search(parse_query(11,query,now=now))
    filename='891de3c7-1716-4188-a3f1-aabb95c98661.mp4'
    try:
        message(store,1,'Согласуй договор',now=now,**{'from':{'id':22,'first_name':'Погода','username':'weather'}})
        message(store,2,'Погода: утром прошёл снег',now=now,document=dict(file_id='x',file_unique_id='x',file_name=filename))
        message(store,3,text=None,now=now,document=dict(file_id='y',file_unique_id='y',file_name='technical-only.mp4'))
        drain(index)
        checks['author_not_exact']=all(r.source_id!=1 for r in search('--exact погода')) and search('--exact weather')==[]
        checks['media_type_not_exact']=search('--exact Текст')==[]
        normal=search('погода');checks['normal_excerpt_no_uuid']=bool(normal) and all(filename not in r.excerpt for r in normal)
        checks['author_not_protected']=all(r.source_id!=1 or r.lexical_rank is None for r in normal)
        exact=search('--exact '+filename);checks['explicit_filename_retained']=len(exact)==1 and filename in exact[0].excerpt and exact[0].match_reason=='Совпадение имени файла'
        checks['metadata_only_not_semantic']=all(r.source_id!=3 for r in search('--semantic погода'))
    finally:store.db.close()
    import psutil
    report=dict(format=1,result='PASS' if all(checks.values()) else 'FAIL',scope='SOURCE_PROJECTION_AND_RESULT_EXCERPT',embedding='Real pinned E5',checks=checks,seconds=time.monotonic()-started,rss_bytes=psutil.Process().memory_info().rss,production_equivalence=False,semantic_quality='NOT_EVALUATED_BY_THIS_REGRESSION',production='NOT_TOUCHED')
    a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_bytes((json.dumps(report,indent=2)+'\n').encode());print(json.dumps(report));raise SystemExit(report['result']!='PASS')
if __name__=='__main__':main()
