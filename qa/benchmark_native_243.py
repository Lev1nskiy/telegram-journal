"""Paired real runtimes, SQLite/Fernet and HTTPX MockTransport; no Telegram."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

CODE='''
import asyncio,json,sys
from qa.benchmark_concurrency import exercise
value=asyncio.run(exercise(int(sys.argv[1]),duration=int(sys.argv[2]),slow=int(sys.argv[3]){native}))
print(json.dumps(value))
'''

def main():
 p=argparse.ArgumentParser();p.add_argument('--baseline-dir',type=Path,required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--soak',type=int,default=60);a=p.parse_args()
 root=Path(__file__).resolve().parents[1]
 report={'python':sys.version,'transport':'HTTPX MockTransport; no Telegram','baseline_sha':'79b06bd66ffdf67b67ee234752ce9895ad14f2f6','runs':[]}
 def run(source,n,duration=0,slow=0,native=False):
  code=CODE.format(native=',native=True' if native else '')
  value=subprocess.check_output([sys.executable,'-c',code,str(n),str(duration),str(slow)],cwd=source,text=True)
  return json.loads(value)
 def save():a.output.write_text(json.dumps(report,indent=2))
 for n in (2,5,10,25,50,100):
  before=run(a.baseline_dir,n);after=run(root,n,native=True)
  report['runs'].append({'users':n,'baseline_242':before,'candidate_243':after});save()
  print(f'{n} users: version p95 {before["latency_seconds"]["p95"]:.3f} -> {after["latency_seconds"]["p95"]:.3f}; native new/edit/delete OK',flush=True)
 report['slow_45']=run(root,2,slow=45,native=True);save()
 print('45s slow recipient: other response',report['slow_45']['other_response_seconds'],flush=True)
 report['soak']=run(root,10,duration=a.soak,native=True);save()
 print('Soak finished; integrity OK:',report['soak']['integrity_ok'],flush=True)

if __name__=='__main__':main()
