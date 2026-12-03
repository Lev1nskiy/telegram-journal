"""Ограниченный smoke: реальные временные SQLite/Fernet профили, без live-сетей."""
import argparse,json,sys,time,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))

def main():
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path);a=p.parse_args()
    names=json.loads((ROOT/'qa/deployment_smoke_catalog.json').read_bytes())
    if not 30<=len(names)<=50 or len(names)!=len(set(names)):raise ValueError('SMOKE_CATALOG_INVALID')
    suite=unittest.defaultTestLoader.loadTestsFromNames(names)
    from qa.report_suite_2451 import Result
    start=time.monotonic();result=unittest.TextTestRunner(verbosity=1,resultclass=Result).run(suite);elapsed=time.monotonic()-start
    good=result.wasSuccessful() and result.testsRun==len(names) and not result.skipped
    report=dict(format=1,mode='DEPLOYMENT_SMOKE',result='PASS' if good else 'FAIL',tests_run=result.testsRun,pass_count=sum(v['status']=='PASS' for v in result.outcomes),skip=len(result.skipped),seconds=elapsed,outcomes=result.outcomes,live_network=False)
    if a.output:a.output.write_bytes((json.dumps(report,indent=2)+'\n').encode())
    print(json.dumps({k:v for k,v in report.items() if k!='outcomes'}),flush=True)
    raise SystemExit(not good)
if __name__=='__main__':main()
