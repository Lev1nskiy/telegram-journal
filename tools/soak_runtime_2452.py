"""Real-time synthetic runtime soak with a bounded observer; no real Telegram/Groq."""
import argparse,asyncio,hashlib,json,sys,time
from collections import deque
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from qa.benchmark_concurrency import exercise
from qa.test_concurrency import FakeAPI


class History:
    def __init__(self):self.items=deque(maxlen=512);self.total=0;self.first_other=None
    def append(self,item):
        self.items.append(item);self.total+=1
        if self.first_other is None and item[2].get('chat_id')==12:self.first_other=item[0]
    def __len__(self):return self.total
    def __iter__(self):return iter(self.items)
    def __getitem__(self,key):
        low=self.total-len(self.items)
        if isinstance(key,slice):
            start=key.start or 0;stop=self.total if key.stop is None else key.stop
            if start<low:raise RuntimeError('Observer history exceeded for one batch')
            return list(self.items)[start-low:stop-low:key.step]
        if key<low:raise IndexError(key)
        return list(self.items)[key-low]


def main():
    p=argparse.ArgumentParser();p.add_argument('--seconds',type=int,default=3600);p.add_argument('--users',type=int,default=10);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    if not 1<=a.seconds<=86400 or not 2<=a.users<=100:p.error('bounds')
    root=Path(__file__).resolve().parents[1]
    def hashes():return {v.relative_to(root).as_posix():hashlib.sha256(v.read_bytes()).hexdigest() for v in [*root.glob('*.py'),root/'nlp/v3/actionability-v3.json.gz']}
    before=hashes();start=time.time();report={'state':'RUNNING','requested_seconds':a.seconds,'synthetic_only':True,'observer_max_retained_sends':512,'source_sha256':before,'started_at':start}
    a.output.write_text(json.dumps(report,indent=2)+'\n');original=FakeAPI.__init__
    def init(api):original(api);api.sent=History()
    with patch.object(FakeAPI,'__init__',new=init):result=asyncio.run(exercise(a.users,duration=a.seconds,native=True))
    result.pop('other_response_seconds',None)
    report.update(run=result,source_unchanged=before==hashes(),finished_at=time.time())
    report['state']='PASS' if report['source_unchanged'] and result['integrity_ok'] and result['metrics'].get('accepted')==result['metrics'].get('processed') else 'FAIL'
    a.output.write_text(json.dumps(report,indent=2)+'\n');print(report['state'])
    if report['state']!='PASS':raise SystemExit(1)

if __name__=='__main__':main()
