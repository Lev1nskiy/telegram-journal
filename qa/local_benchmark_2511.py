"""Единая автономная точка входа; исходные benchmark-скрипты сохраняются."""
import argparse,json,os,platform,runpy,subprocess,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
TASKS={'memory':'benchmark_memory_2511','nlp-audit':'evaluate_audit_2511','relevance':'benchmark_relevance_2511','language':'benchmark_language_2511','dataset':'audit_semantic_2511','search-regression':'benchmark_search_regression_2511'}
TASKS.update({'memory-acceptance':'benchmark_memory_acceptance_2511','search-ranked':'benchmark_search_ranked_2511'})
def main():
    p=argparse.ArgumentParser();p.add_argument('--task',choices=sorted(TASKS),required=True);a,rest=p.parse_known_args()
    def git(*values):
        return subprocess.check_output(['git','-C',str(ROOT),*values],text=True).strip()
    commit=git('rev-parse','HEAD')
    dirty=bool(git('status','--porcelain'))
    if os.name=='nt':
        from qa.local_qa_2511 import windows_import_compat
        windows_import_compat()
    if a.task=='language':os.environ['JOURNAL_BENCHMARK_LOCAL']='1'
    sys.argv=[TASKS[a.task],*rest];runpy.run_module('qa.'+TASKS[a.task],run_name='__main__')
    if '--output' in rest:
        path=Path(rest[rest.index('--output')+1]);report=json.loads(path.read_bytes())
        report['local_execution']=dict(source_commit=commit,working_tree_dirty=dirty or commit!=git('rev-parse','HEAD') or bool(git('status','--porcelain')),platform=platform.platform(),production_equivalence=False,github_actions_required=False)
        path.write_bytes((json.dumps(report,ensure_ascii=False,indent=2)+'\n').encode())
if __name__=='__main__':main()
