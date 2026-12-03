"""Фактический прогресс unittest; счётчик завершённых проверок не означает PASS."""
import argparse,json,sys,time,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from qa.report_suite_2451 import Result

def run_checks(suite,mode):
    total=suite.countTestCases()
    class Progress(Result):
        def __init__(self,*args,**kwargs):
            super().__init__(*args,**kwargs);self.completed=0
        def stopTest(self,test):
            super().stopTest(test)
            self.completed+=1;done=self.completed
            # stderr unittest объединён со stdout установщика. Отдельная строка
            # не даст точкам прогресса скрыть marker от reader.
            if done==1 or done%10==0 or done==total:print(f'\nJOURNAL_TESTS:{done}/{total}',flush=True)
    start=time.monotonic();result=unittest.TextTestRunner(verbosity=1,resultclass=Progress).run(suite)
    good=result.wasSuccessful() and total>0 and result.testsRun==total and len(result.outcomes)==total and all(v['status']=='PASS' for v in result.outcomes)
    return dict(format=1,mode=mode,result='PASS' if good else 'FAIL',tests_run=result.testsRun,pass_count=sum(v['status']=='PASS' for v in result.outcomes),skip=len(result.skipped),seconds=time.monotonic()-start,outcomes=result.outcomes,live_network=False)

def main():
    suite=unittest.defaultTestLoader.discover(str(ROOT/'qa'));report=run_checks(suite,'FULL_LOCAL')
    print(json.dumps({k:v for k,v in report.items() if k!='outcomes'}),flush=True)
    raise SystemExit(report['result']!='PASS')
if __name__=='__main__':main()
