"""Run Linux full suite, or explicitly scoped Windows portable checks.

Portable checks are never release/installer acceptance. The original full suite
remains executable without exclusions on Linux, including every isolation test.
"""
import argparse
import json
from pathlib import Path
import platform
import sys
import time
import unittest
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))

# These exact tests failed on the unmodified authentic baseline under Windows.
WINDOWS_ONLY_BLOCKS={
 'test_native_access.NativeRuntimeTest': 'POSIX unlink of open SQLite files',
 'test_release_files.ReleaseTest': 'POSIX dir_fd, O_DIRECTORY and symlinks',
 'test_runtime_recovery.DeploymentSecurityTest': 'Linux bash, permissions and nofollow',
 'test_runtime_recovery.RecoveryTest': 'POSIX child process and unlink semantics',
 'test_servercheap_stabilization.StabilizationTest.test_second_process_lock_blocks_before_database_open':'Linux flock process contract',
 'unittest.loader._FailedTest.test_application_backup':'Linux pwd account database',
 'unittest.loader._FailedTest.test_regression_21':'Linux pwd backup import',
}


def flatten(suite):
 for item in suite:
  if isinstance(item,unittest.TestSuite):yield from flatten(item)
  else:yield item


class Result(unittest.TextTestResult):
 def __init__(self,*args,**kwargs):super().__init__(*args,**kwargs);self.outcomes={}
 def addSuccess(self,t):super().addSuccess(t);self.outcomes.setdefault(t.id(),'PASS')
 def addFailure(self,t,e):super().addFailure(t,e);self.outcomes[t.id()]='FAIL'
 def addError(self,t,e):super().addError(t,e);self.outcomes[t.id()]='ERROR'
 def addSkip(self,t,r):super().addSkip(t,r);self.outcomes[t.id()]='SKIP'
 def addSubTest(self,t,s,e):
  super().addSubTest(t,s,e)
  if e:self.outcomes[t.id()]='FAIL'


def main():
 p=argparse.ArgumentParser();p.add_argument('--portable',action='store_true');p.add_argument('--output',type=Path,required=True);a=p.parse_args()
 tests=list(flatten(unittest.defaultTestLoader.discover(str(ROOT/'qa'))));selected=[];blocked=[]
 for test in tests:
  reason=next((v for k,v in WINDOWS_ONLY_BLOCKS.items() if test.id().startswith(k)),None)
  if a.portable and sys.platform=='win32' and reason:blocked.append({'test':test.id(),'status':'BLOCKED','reason':reason})
  else:selected.append(test)
 start=time.perf_counter();result=unittest.TextTestRunner(verbosity=2,resultclass=Result).run(unittest.TestSuite(selected))
 report={'format':1,'platform':platform.platform(),'python':platform.python_version(),'scope':'portable checks; NOT Linux acceptance' if a.portable else 'full suite',
         'run':result.testsRun,'pass':sum(v=='PASS' for v in result.outcomes.values()),'fail':sum(v=='FAIL' for v in result.outcomes.values()),
         'errors':sum(v=='ERROR' for v in result.outcomes.values()),'blocked':blocked,'seconds':time.perf_counter()-start,
         'outcomes':[{'test':k,'status':v} for k,v in result.outcomes.items()],'result':'PASS' if result.wasSuccessful() else 'FAIL'}
 a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
 raise SystemExit(not result.wasSuccessful())

if __name__=='__main__':main()
