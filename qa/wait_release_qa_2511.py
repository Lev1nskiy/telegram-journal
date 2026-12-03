"""Ожидает завершённые dependency runs exact SHA; не принимает предыдущий commit."""
import argparse,json,os,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from ops.ci_evidence import GitHub
def main():
    p=argparse.ArgumentParser();p.add_argument('--workflow',required=True);p.add_argument('--sha',required=True);p.add_argument('--run-id',type=int,default=0);a=p.parse_args()
    api=GitHub('Lev1nskiy/telegram-journal',os.environ['GITHUB_TOKEN']);end=time.monotonic()+3000
    while time.monotonic()<end:
        runs=[api.request(f'/actions/runs/{a.run_id}')] if a.run_id else api.request('/actions/workflows/'+a.workflow+'/runs?branch=release%2Fservercheap-2.5.1.1&per_page=30')['workflow_runs']
        selected=next((v for v in runs if v['head_sha']==a.sha),None)
        if selected and selected['status']=='completed':
            if selected['conclusion']!='success':raise SystemExit('DEPENDENCY_QA_FAILED: '+str(selected['id']))
            with open(os.environ['GITHUB_OUTPUT'],'a') as stream:stream.write('run_id='+str(selected['id'])+'\n')
            print('Verified dependency run',selected['id']);return
        print('Ожидается exact-SHA QA:',a.workflow,flush=True);time.sleep(30)
    raise SystemExit('DEPENDENCY_QA_TIMEOUT')
if __name__=='__main__':main()
