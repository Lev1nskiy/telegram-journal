"""Reproducible complete unittest report; exceptions remain in stderr, no live secrets."""
import argparse,hashlib,json,platform,sys,time,unittest,subprocess,os
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

class Result(unittest.TextTestResult):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs);self.outcomes=[]
    def addSuccess(self,test):
        super().addSuccess(test);self.outcomes.append({'test':test.id(),'status':'PASS'})
    def addFailure(self,test,err):
        super().addFailure(test,err);self.outcomes.append({'test':test.id(),'status':'FAIL'})
    def addError(self,test,err):
        super().addError(test,err);self.outcomes.append({'test':test.id(),'status':'ERROR'})
    def addSkip(self,test,reason):
        super().addSkip(test,reason);self.outcomes.append({'test':test.id(),'status':'SKIP','reason':reason})
    def addExpectedFailure(self,test,err):
        super().addExpectedFailure(test,err);self.outcomes.append({'test':test.id(),'status':'EXPECTED_FAILURE'})
    def addUnexpectedSuccess(self,test):
        super().addUnexpectedSuccess(test);self.outcomes.append({'test':test.id(),'status':'UNEXPECTED_SUCCESS'})


def main():
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    start=time.perf_counter();suite=unittest.defaultTestLoader.discover(str(ROOT/'qa'))
    result=unittest.TextTestRunner(verbosity=2,resultclass=Result).run(suite)
    hashes={v.relative_to(ROOT).as_posix():hashlib.sha256(v.read_bytes()).hexdigest()
            for v in ROOT.rglob('*.py') if '.git' not in v.parts and '__pycache__' not in v.parts}
    report={'format':1,'python':platform.python_version(),'platform':platform.platform(),'tests_run':result.testsRun,
            'pass':sum(v['status']=='PASS' for v in result.outcomes),'fail':len(result.failures),
            'errors':len(result.errors),'skip':len(result.skipped),'seconds':time.perf_counter()-start,
            'result':'PASS' if result.wasSuccessful() else 'FAIL','outcomes':result.outcomes,'source_sha256':hashes,
            'real_telegram_groq':'NOT RUN; HTTPX mocks in unit/integration tests'}
    report.update(source_commit=subprocess.check_output(['git','-C',str(ROOT),'rev-parse','HEAD'],text=True).strip(),
        manifest_sha256=hashlib.sha256((ROOT/'SHA256SUMS').read_bytes()).hexdigest(),github_run_id=os.environ.get('GITHUB_RUN_ID'))
    a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_text(json.dumps(report,indent=2)+'\n')
    raise SystemExit(not result.wasSuccessful())

if __name__=='__main__':main()
