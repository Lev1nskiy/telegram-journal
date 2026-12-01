"""Bounded real-time synthetic core soak, hashes the exact runtime source at both ends."""
import argparse,asyncio,hashlib,json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from qa.benchmark_concurrency import exercise


def main():
 p=argparse.ArgumentParser();p.add_argument('--seconds',type=int,default=900);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
 if not 1<=a.seconds<=86400:p.error('seconds must be 1..86400')
 root=Path(__file__).resolve().parents[1]
 def hashes():return {p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in root.glob('*.py')}
 before=hashes()
 report={'format':1,'synthetic_only':True,'source_hashes':before,'state':'RUNNING','requested_seconds':a.seconds}
 a.output.write_text(json.dumps(report,indent=2)+'\n')
 report['run']=asyncio.run(exercise(10,duration=a.seconds,native=True))
 report['source_unchanged']=before==hashes();report['state']='PASS' if report['source_unchanged'] and report['run']['integrity_ok'] else 'FAIL'
 a.output.write_text(json.dumps(report,indent=2)+'\n');print(report['state'])


if __name__=='__main__':main()
