"""Разделяет память ONNX от памяти корпуса/оценщика в чистом процессе."""
import argparse
import json
from pathlib import Path
import resource
import sys
import time
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from qa.research_search_250 import prepare_model
from search_model import OnnxEncoder


def main():
    p=argparse.ArgumentParser();p.add_argument('--optimization',choices=('all','basic','disabled'),required=True)
    p.add_argument('--work',type=Path,required=True);a=p.parse_args()
    import psutil
    process=psutil.Process()
    spec=prepare_model('e5-small-int8',a.work/'model')
    spec.update(ort_optimization=a.optimization,disable_prepacking=True)
    before=process.memory_info().rss;encoder=OnnxEncoder(spec,a.work/'model')
    start=time.perf_counter();encoder.load();cold=time.perf_counter()-start
    loaded=process.memory_info().rss;times=[]
    for i in range(15):
        start=time.perf_counter();encoder.encode(['Где мы договорились встретиться возле вокзала?'],query=True)
        times.append(time.perf_counter()-start)
    print('MEMORY_PROBE '+json.dumps(dict(optimization=a.optimization,disable_prepacking=True,
        before=before,loaded=loaded,after=process.memory_info().rss,peak=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*1024,
        cold_seconds=cold,first_seconds=times[0],warm_seconds=sum(times[1:])/len(times[1:]))),flush=True)


if __name__=='__main__':main()
