"""Sequential paired authentic source runtimes with identical controlled HTTPX load."""
import argparse,json,subprocess,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
p=argparse.ArgumentParser();p.add_argument('--baseline-dir',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
CODE='import asyncio,json,sys;from qa.benchmark_concurrency import exercise;print(json.dumps(asyncio.run(exercise(int(sys.argv[1]),slow=int(sys.argv[2]),native=True))))'
def run(src,n,slow=0):
 value=subprocess.run([sys.executable,'-c',CODE,str(n),str(slow)],cwd=src,capture_output=True,text=True,check=True,timeout=180)
 return json.loads(value.stdout.splitlines()[-1])
report={'synthetic_only':True,'baseline_sha':'ebf1f93da7a56225943f50095ae2adcd8c7065e4','transport':'HTTPX MockTransport, no real Telegram/Groq','runs':[],'limitations':'Sequential version pairs, shared development host with a background soak; no VPS equivalence or hard capacity claim.'}
for n in (2,5,10,25,50,100):
 report['runs'].append(dict(users=n,baseline=run(a.baseline_dir,n),candidate=run(ROOT,n)));a.output.write_text(json.dumps(report,indent=2)+'\n');print(n,'complete',flush=True)
report['slow_45']={'baseline':run(a.baseline_dir,2,45),'candidate':run(ROOT,2,45)}
a.output.write_text(json.dumps(report,indent=2)+'\n');print('slow recipient complete',flush=True)
