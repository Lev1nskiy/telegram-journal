"""Автономные функциональные проверки, без Actions, sudo и production данных."""
import argparse,hashlib,json,os,platform,subprocess,sys,time,types,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

def windows_import_compat():
    # Только переносимые функциональные тесты; это НЕ Linux security proof.
    import psutil,msvcrt
    sys.modules['resource']=types.SimpleNamespace(RUSAGE_SELF=0,getrusage=lambda _:types.SimpleNamespace(ru_maxrss=psutil.Process().memory_info().rss//1024))
    def flock(fd,flags):
        if hasattr(fd,'fileno'):fd=fd.fileno()
        previous=os.lseek(fd,0,os.SEEK_CUR);os.lseek(fd,0,os.SEEK_SET)
        try:msvcrt.locking(fd,msvcrt.LK_UNLCK if flags&8 else msvcrt.LK_NBLCK if flags&4 else msvcrt.LK_LOCK,1)
        finally:os.lseek(fd,previous,os.SEEK_SET)
    sys.modules['fcntl']=types.SimpleNamespace(LOCK_EX=2,LOCK_NB=4,LOCK_UN=8,flock=flock)

def main():
    p=argparse.ArgumentParser();p.add_argument('--source',type=Path,default=ROOT);p.add_argument('--output',type=Path,required=True);a=p.parse_args();source=a.source.resolve();sys.path.insert(0,str(source));git_env=os.environ.copy()
    commit=subprocess.check_output(['git','-C',str(source),'rev-parse','HEAD'],text=True,env=git_env).strip()
    excluded={'test_application_backup','test_release_files','test_regression_21','test_experimental','test_runtime_recovery'} if os.name=='nt' else set()
    if os.name=='nt':windows_import_compat()
    modules=sorted('qa.'+v.stem for v in (source/'qa').glob('test*.py') if v.stem not in excluded)
    from qa.report_suite_2451 import Result
    start=time.monotonic();suite=unittest.defaultTestLoader.loadTestsFromNames(modules)
    excluded_cases=[]
    if os.name=='nt':
        def cases(s):
            for item in s:
                if isinstance(item,unittest.TestSuite):yield from cases(item)
                else:yield item
        selected=[]
        for case in cases(suite):
            unsupported=any(v in case.id() for v in ('.NativeRuntimeTest.','.test_runtime_recovery.RecoveryTest.','.test_second_process_lock_blocks_before_database_open','.test_legacy_key_requires_private_parent_and_token_requires_private_file'))
            if unsupported:excluded_cases.append(dict(test=case.id(),status='NOT_RUN',reason='POSIX/subprocess or Linux fixture not portable to Windows'))
            else:selected.append(case)
        suite=unittest.TestSuite(selected)
    result=unittest.TextTestRunner(verbosity=1,resultclass=Result).run(suite)
    good=result.wasSuccessful() and len(result.outcomes)==result.testsRun and result.testsRun>0 and all(v['status']=='PASS' for v in result.outcomes)
    dirty=bool(subprocess.check_output(['git','-C',str(source),'status','--porcelain','--untracked-files=no'],text=True,env=git_env).strip())
    report=dict(format=1,result='PASS' if good else 'FAIL',source_commit=commit,working_tree_dirty=dirty,platform=platform.platform(),python=platform.python_version(),scope='PORTABLE_FUNCTIONAL' if os.name=='nt' else 'NATIVE_REGRESSION',tests_run=result.testsRun,pass_count=sum(v['status']=='PASS' for v in result.outcomes),fail=len(result.failures),errors=len(result.errors),skip=len(result.skipped),seconds=time.monotonic()-start,outcomes=result.outcomes,modules=modules,excluded_modules=sorted(excluded),limitations=['Linux ownership/systemd/cgroup/install not exercised on Windows'] if os.name=='nt' else ['Privileged install/isolation not executed by unittest'],manifest_sha256=hashlib.sha256((source/'SHA256SUMS').read_bytes()).hexdigest())
    report['excluded_cases']=excluded_cases
    a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_bytes((json.dumps(report,indent=2)+'\n').encode());raise SystemExit(not good)
if __name__=='__main__':main()
