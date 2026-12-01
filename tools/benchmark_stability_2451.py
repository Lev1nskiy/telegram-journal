"""Paired authentic runtimes; controlled transport, optional real-time soak; no cloud."""
import argparse,json,subprocess,sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
CODE='''import asyncio,json,sys;from qa.benchmark_concurrency import exercise;print(json.dumps(asyncio.run(exercise(int(sys.argv[1]),duration=int(sys.argv[2]),slow=int(sys.argv[3]),native=True))))'''


def main():
 p=argparse.ArgumentParser();p.add_argument('--baseline-dir',type=Path,required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--soak',type=int,default=900);a=p.parse_args()
 report={'format':1,'transport':'HTTPX MockTransport; synthetic only; no Telegram or Groq',
         'baseline_sha':'2b7a9eba5129d65d548d450a46225fe447801f41','runs':[]}
 def run(source,n,duration=0,slow=0):
  result=subprocess.run([sys.executable,'-c',CODE,str(n),str(duration),str(slow)],cwd=source,capture_output=True,text=True,timeout=max(180,duration+120))
  if result.returncode:raise RuntimeError('Controlled load subprocess failed')
  return json.loads(result.stdout.splitlines()[-1])
 def save():a.output.write_text(json.dumps(report,indent=2)+'\n')
 for n in (2,5,10,25,50,100):
  report['runs'].append({'users':n,'baseline':run(a.baseline_dir,n),'candidate':run(ROOT,n)});save();print(f'{n} profiles: complete',flush=True)
 report['slow_45']={'baseline':run(a.baseline_dir,2,slow=45),'candidate':run(ROOT,2,slow=45)};save();print('45s delayed recipient: complete',flush=True)
 # Sequential paired clocks, no overlapping versions competing for CPU.
 report['soak_candidate']=run(ROOT,10,duration=a.soak);save();print('Candidate soak complete',flush=True)
 report['soak_baseline']=run(a.baseline_dir,10,duration=min(a.soak,60));save();print('Baseline soak complete',flush=True)


if __name__=='__main__':main()
