"""19 review reports из raw evidence. Не production trust/bootstrap и не замена CI.

Отсутствующий/неверный source SHA остаётся NOT_VERIFIED; semantic NO_GO не
переписывается успешным завершением benchmark job.
"""
import argparse,hashlib,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def main():
    p=argparse.ArgumentParser();p.add_argument('--inputs',type=Path,required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--commit',required=True);p.add_argument('--qa-run',required=True);p.add_argument('--systemd-run');p.add_argument('--fast-run');a=p.parse_args();a.output.mkdir(parents=True,exist_ok=True)
    def read(path):
        try:return json.loads(path.read_bytes())
        except FileNotFoundError:return dict(result='NOT_VERIFIED',reason='MISSING_EVIDENCE',path=str(path))
    def local(name):return read(a.inputs/name)
    def artifact(run,name,file='report.json'):return read(a.inputs/'intelligence-2511/evidence'/str(run)/name/file) if run else dict(result='NOT_VERIFIED',reason='RUN_NOT_PROVIDED')
    def write(name,value):
        envelope=dict(format=1,review_package_commit=a.commit,artifact_purpose='REVIEW_ONLY_NOT_PRODUCTION_TRUST',provenance='Источник и SHA измерения указаны во вложенных raw reports; не все исследования выполнены на финальном commit.',data=value)
        (a.output/(name+'.json')).write_bytes((json.dumps(envelope,ensure_ascii=False,indent=2)+'\n').encode())
    qa=artifact(a.qa_run,'qa-251-candidate');baseline=artifact(a.qa_run,'qa-251-baseline');integration=a.inputs/'intelligence-2511/evidence'/str(a.qa_run)/'integration-251'
    full=artifact(a.systemd_run,'systemd-2511');fast=artifact(a.fast_run,'fast-systemd-2511')
    search=local('relevance-2511-local.json');bge=local('relevance-2511-bge-local.json');qwen=local('qwen-reranker-2511-local.json')
    write('search_baseline',dict(result='MEASURED',metrics=search.get('reports',{}),limits='Пары synthetic; не end-to-end P@5 и не production'))
    write('search_candidate',dict(result='NO_GO',mmarco=search,bge=bge,qwen_weather_probe=qwen))
    write('search_hard_negatives',dict(result='MEASURED',mmarco_junk=[v for v in search.get('observations',[]) if v.get('junk')],bge_junk=[v for v in bge.get('observations',[]) if v.get('junk')],independent_human_audit=False))
    write('search_score_calibration',dict(result='NO_GO',mmarco=search.get('selection_grid'),bge=bge.get('selection_grid'),selected=None))
    outcomes=qa.get('outcomes',[])
    def subset(names):
        rows=[v for v in outcomes if any(n in v['test'] for n in names)]
        return dict(result='PASS' if rows and all(v['status']=='PASS' for v in rows) and qa.get('source_commit')==a.commit else 'NOT_VERIFIED',outcomes=rows,source_commit=qa.get('source_commit'))
    write('search_index_quality',subset(['test_relevance_2511','test_search_index_250']))
    write('memory_baseline',artifact(a.qa_run,'qa-251-candidate','memory-baseline.json'))
    write('memory_candidate',artifact(a.qa_run,'qa-251-candidate','memory-candidate.json'))
    write('memory_contextual_quality',subset(['test_cross_message_v3','test_language_2511','test_multitask_v3']))
    write('dataset_semantic_audit',dict(historical=artifact(a.qa_run,'qa-251-candidate','dataset-semantic-audit.json'),new_audit=artifact(a.qa_run,'qa-251-candidate','natural-language-audit-v2.json'),independent_human_audit=False,independent_reference_llm=False))
    model_reports=[]
    for path in (a.inputs/'intelligence-2511/evidence').rglob('report.json'):
        value=read(path)
        if isinstance(value.get('model'),dict) and value['model'].get('id'):
            model_reports.append(dict(path=str(path),sha256=hashlib.sha256(path.read_bytes()).hexdigest(),source_commit=value.get('source_commit'),model=value['model']['id'],result=value.get('result','INCOMPLETE'),experiments=value.get('experiments',[]),checkpoint=value.get('checkpoint')))
    write('llm_failure_analysis',dict(result='NO_GO',cause_codes=['INTENT_VS_FULL_EXTRACTION_COMPARISON','STRICT_SPAN_SEMANTICS','SYNTHETIC_GOLD_REVIEW_REQUIRED','COMPACT_ROLE_INTENT_QUALITY','RESOURCE_LATENCY'],historical_metrics_not_universal_model_limit=True,raw_reports=model_reports))
    write('llm_comparison',dict(result='NO_GO',selected=None,experiments=[dict(model=r['model'],source_commit=r['source_commit'],complete=r['result']=='PASS',context=e['context'],variant=e['variant'],metrics={k:v for k,v in e.items() if k!='observations'}) for r in model_reports for e in r['experiments']]))
    write('structured_output',dict(result='STRUCTURE_MEASURED_QUALITY_NO_GO',rates=[dict(model=r['model'],variant=e['variant'],context=e['context'],json=e.get('json_valid_rate'),schema=e.get('schema_valid_rate'),evidence=e.get('evidence_valid_rate'),validated_metrics=e.get('validated_metrics')) for r in model_reports for e in r['experiments']]))
    write('context_ablation',dict(result='NOT_VERIFIED_FULL_MATRIX',measured_token_windows=sorted({e['context'] for r in model_reports for e in r['experiments']}),missing=['256','512','4096','5/10/20-message semantic matrix'],deterministic_context_tests=subset(['test_cross_message_v3','test_language_2511'])))
    write('resource_model',dict(whole_profile=read(integration/'resource-profile.json'),profile_matrix=read(integration/'profiles.json'),semantic_head=local('semantic-language-2511/report.json'),active_llm=False,active_reranker=False))
    write('regression',dict(result='PASS' if qa.get('source_commit')==a.commit and qa.get('result')=='PASS' and qa.get('skip')==0 and qa.get('fail')==0 and qa.get('errors')==0 else 'NOT_VERIFIED',baseline=baseline,candidate=qa,qa_run=a.qa_run))
    write('smoke_suite',dict(local_portable=local('smoke-2511-local.json'),fast_linux=fast.get('checks',{}).get('protected_deployment_diagnostics',{}),catalog=json.loads((ROOT/'qa/deployment_smoke_catalog.json').read_bytes())))
    f=full.get('checks',{}).get('protected_deployment_diagnostics',{});s=fast.get('checks',{}).get('protected_deployment_diagnostics',{})
    ft=f.get('phase_durations_seconds',{}).get('tests');st=s.get('phase_durations_seconds',{}).get('tests')
    write('deployment_performance',dict(result='MEASURED' if ft and st and full.get('source_commit')==a.commit and fast.get('source_commit')==a.commit else 'NOT_VERIFIED',full_local=full,verified_fast=fast,local_test_cost_reduction=(1-st/ft) if ft and st else None,comparison_scope='tests phase; не общее время pip/assets/backup/recovery'))
    write('soak',dict(run_id=a.qa_run,source_commit=a.commit,report=read(integration/'soak.json'),active_model_120_minutes='NOT_VERIFIED'))
    write('readiness',dict(result='NO_GO',profile='FULL_INTELLIGENCE',engineering_ci=qa.get('result','NOT_VERIFIED'),full_install=full.get('result','NOT_VERIFIED'),fast_install=fast.get('result','NOT_VERIFIED'),blockers=['NATURAL_LANGUAGE_AUDIT_V2_QUALITY','SEARCH_RELEVANCE_QUALITY','FULL_CONTEXT_ABLATION','INDEPENDENT_SEMANTIC_AUDIT','ACTIVE_MODEL_120_MIN_SOAK','LIVE_TELEGRAM_IPHONE'],production='NOT_TOUCHED',merge='NOT_PERFORMED',llm_selected=None,reranker_selected=None))
    print('Создано 19 review reports; общий интеллектуальный допуск NO_GO')
if __name__=='__main__':main()
