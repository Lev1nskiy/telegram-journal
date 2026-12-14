"""Проверяемый review-пакет из Git, без Actions и автоматического допуска."""
import argparse,hashlib,json,shutil,subprocess,sys,time,stat,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tools.release_manifest import parse,verify,tree_files
from ops.verify_local_release import (BASELINE, BASELINE_252, VERSION_NEXT, DEFERRED_GATES, REPOSITORY,
                                     quality_gates, stable_scope, QUALITY_REPORTS, NATIVE_REPORTS, LIVE_REPORTS)


def checked_archive(source, destination, commit):
    _, files = tree_files(ROOT, commit)
    paths = tuple(files)
    shutil.copyfile(source, destination)
    with zipfile.ZipFile(destination) as bundle:
        if bundle.comment != commit.encode("ascii") or len(bundle.infolist()) > 5000:
            raise ValueError("ARCHIVE_COMMIT_MISMATCH")
        for entry in bundle.infolist():
            if stat.S_ISLNK(entry.external_attr >> 16):
                raise ValueError("ARCHIVE_SYMLINK")
            if entry.is_dir():
                if not any(path.startswith(entry.filename) for path in paths):
                    raise ValueError("ARCHIVE_DIRECTORY_INVALID")
                continue
            value = files.pop(entry.filename, None)
            if value is None or entry.file_size != len(value) or bundle.read(entry) != value:
                raise ValueError("ARCHIVE_BLOB_MISMATCH")
        if files:
            raise ValueError("ARCHIVE_INCOMPLETE")


def regression_ok(report, sha, minimum):
    count = report.get("tests_run", 0)
    return (report.get("result") == "PASS" and report.get("source_commit") == sha
            and report.get("working_tree_dirty") is False and count >= minimum
            and len(report.get("outcomes", [])) == count
            and all(row.get("status") == "PASS" for row in report["outcomes"]))


def main():
    p=argparse.ArgumentParser();p.add_argument('--reports',type=Path,required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--archive',type=Path);a=p.parse_args()
    next_release = f'VERSION = "{VERSION_NEXT}"' in (ROOT / 'bot_22_experimental.py').read_text(encoding='utf-8').splitlines()
    if next_release and not a.archive:
        p.error('Нужен --archive из Linux-репетиции того же SHA')
    commit=subprocess.check_output(['git','-C',str(ROOT),'rev-parse','HEAD'],text=True).strip()
    if subprocess.check_output(['git','-C',str(ROOT),'status','--porcelain','--untracked-files=no']).strip():raise ValueError('COMMIT_CHANGES_BEFORE_PACKAGING')
    manifest=verify(ROOT,commit,ROOT,True);regression=json.loads((a.reports/'regression.json').read_bytes())
    if regression.get('source_commit')!=commit or regression.get('working_tree_dirty'):raise ValueError('EXACT_SHA_LOCAL_REPORT_REQUIRED')
    a.output.mkdir(parents=True,exist_ok=False);target=a.output/'reports';target.mkdir();inventory={}
    for file in sorted(a.reports.glob('*.json')):
        if file.is_symlink():raise ValueError('REPORT_SYMLINK')
        shutil.copyfile(file,target/file.name);inventory[file.name]=hashlib.sha256(file.read_bytes()).hexdigest()
    archive=a.output/'source.zip'
    if a.archive:
        checked_archive(a.archive, archive, commit)
    else:
        subprocess.run(['git','-C',str(ROOT),'archive','--format=zip','--output',str(archive.resolve()),commit],check=True)
    archive_sha256=hashlib.sha256(archive.read_bytes()).hexdigest()
    def report(name):
        path=target/name;return json.loads(path.read_bytes()) if path.exists() else {}
    baseline=report('baseline.json')
    baseline_sha = BASELINE_252 if next_release else BASELINE
    gates = quality_gates(target, commit, archive_sha256, next_release=next_release)
    gates["manifest"] = "PASS"
    gates["regression"] = "PASS" if regression_ok(regression, commit, 500) else "NO_GO"
    gates["baseline_regression"] = "PASS" if regression_ok(baseline, baseline_sha, 1) else "NOT_VERIFIED"
    entries = parse((ROOT/"SHA256SUMS").read_bytes())
    if next_release:
        required = {"voice_normalize.py", "tools/fetch_ios_icons_252.py", "journal_icons.py",
                    "memory_v5.py", "tools/story_insights.py", "ops/baseline_2_5_2.sha256"}
        gates["scope_next"] = "PASS" if required <= entries.keys() else "NO_GO"
        summary = target / "live-readiness-252.json"
        if not summary.exists():
            checks = {key: {"result": gates[key]} for key in ("linux_release", "resource_profile", *LIVE_REPORTS)}
            summary.write_text(json.dumps(dict(source_commit=commit, **checks), indent=2), encoding="utf-8")
            inventory[summary.name] = hashlib.sha256(summary.read_bytes()).hexdigest()
        needed = QUALITY_REPORTS | NATIVE_REPORTS | set(LIVE_REPORTS.values()) | {"memory-v5.json"}
        if not needed <= inventory.keys():
            gates["report_inventory"] = "NOT_VERIFIED"
    else:
        gates["stable_scope"] = "PASS" if stable_scope(entries, (ROOT/"journal_icons.py").read_bytes()) else "NO_GO"
    ready = all(v == "PASS" for v in gates.values())
    now = time.time()
    payload = dict(format=1, repository=REPOSITORY, commit=commit, baseline=baseline_sha,
                   created_at=now, expires_at=now+7*86400, manifest_sha256=manifest["manifest_sha256"],
                   archive_sha256=archive_sha256, reports=inventory, gates=gates,
                   deferred={} if next_release else DEFERRED_GATES,
                   readiness=("READY_TO_DEPLOY" if next_release else "GO") if ready else "NO_GO",
                   privileged_linux=gates["linux_release"], github_actions_required=False)
    if next_release:
        payload["release_version"] = VERSION_NEXT
    canonical=json.dumps(payload,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode();digest=hashlib.sha256(canonical).hexdigest()
    (a.output/'evidence.json').write_bytes((json.dumps({'payload':payload},ensure_ascii=False,indent=2)+'\n').encode())
    (a.output/'review.json').write_bytes((json.dumps(dict(commit=commit,approved_evidence_sha256=digest,readiness=payload['readiness'],gates=gates,deferred=payload['deferred'],approval='NOT_GRANTED: владелец независимо сверяет отчёты и задаёт внешнюю root-owned policy'),ensure_ascii=False,indent=2)+'\n').encode())
    print(json.dumps(dict(output=str(a.output),commit=commit,readiness=payload['readiness'],evidence_sha256=digest)))
if __name__=='__main__':main()
