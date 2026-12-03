"""Проверяемый review-пакет из Git, без Actions и автоматического допуска."""
import argparse,hashlib,json,shutil,subprocess,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tools.release_manifest import verify
from ops.verify_local_release import BASELINE,REPOSITORY
def main():
    p=argparse.ArgumentParser();p.add_argument('--reports',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    commit=subprocess.check_output(['git','-C',str(ROOT),'rev-parse','HEAD'],text=True).strip()
    if subprocess.check_output(['git','-C',str(ROOT),'status','--porcelain','--untracked-files=no']).strip():raise ValueError('COMMIT_CHANGES_BEFORE_PACKAGING')
    manifest=verify(ROOT,commit,ROOT,True);regression=json.loads((a.reports/'regression.json').read_bytes())
    if regression.get('source_commit')!=commit or regression.get('working_tree_dirty'):raise ValueError('EXACT_SHA_LOCAL_REPORT_REQUIRED')
    a.output.mkdir(parents=True,exist_ok=False);target=a.output/'reports';target.mkdir();inventory={}
    for file in sorted(a.reports.glob('*.json')):
        if file.is_symlink():raise ValueError('REPORT_SYMLINK')
        shutil.copyfile(file,target/file.name);inventory[file.name]=hashlib.sha256(file.read_bytes()).hexdigest()
    archive=a.output/'source.zip'
    subprocess.run(['git','-C',str(ROOT),'archive','--format=zip','--output',str(archive.resolve()),commit],check=True)
    def report(name):
        path=target/name;return json.loads(path.read_bytes()) if path.exists() else {}
    baseline=report('baseline.json');nlp=report('nlp-quality.json');search=report('deep-search.json');memory=report('memory-candidate.json');old=report('memory-baseline.json')
    memory_ok=memory.get('source_commit')==commit and old.get('source_commit')==BASELINE and memory.get('frozen_251_sha256')==old.get('frozen_251_sha256') and bool(memory.get('frozen_251_sha256')) and all(memory['historical_frozen_metrics'][k]>=old['historical_frozen_metrics'][k] for k in ('precision','recall'))
    gates=dict(manifest='PASS',regression=regression['result'],baseline_regression='PASS' if baseline.get('result')=='PASS' and baseline.get('source_commit')==BASELINE else 'NOT_VERIFIED',memory_compatibility='PASS' if memory_ok else 'NOT_VERIFIED',nlp_quality=nlp.get('quality_gate','NOT_VERIFIED'),deep_search_quality=search.get('quality_gate','NOT_VERIFIED'))
    ready=all(v=='PASS' for v in gates.values());now=time.time()
    payload=dict(format=1,repository=REPOSITORY,commit=commit,baseline=BASELINE,created_at=now,expires_at=now+7*86400,manifest_sha256=manifest['manifest_sha256'],archive_sha256=hashlib.sha256(archive.read_bytes()).hexdigest(),reports=inventory,gates=gates,readiness='GO' if ready else 'NO_GO',privileged_linux='NOT_VERIFIED',github_actions_required=False)
    canonical=json.dumps(payload,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode();digest=hashlib.sha256(canonical).hexdigest()
    (a.output/'evidence.json').write_bytes((json.dumps({'payload':payload},ensure_ascii=False,indent=2)+'\n').encode())
    (a.output/'review.json').write_bytes((json.dumps(dict(commit=commit,approved_evidence_sha256=digest,readiness=payload['readiness'],gates=gates,approval='NOT_GRANTED: владелец независимо сверяет отчёты и задаёт внешнюю root-owned policy'),ensure_ascii=False,indent=2)+'\n').encode())
    print(json.dumps(dict(output=str(a.output),commit=commit,readiness=payload['readiness'],evidence_sha256=digest)))
if __name__=='__main__':main()
