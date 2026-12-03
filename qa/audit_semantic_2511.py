"""Аудит источников synthetic labels; предупреждение не переписывает gold."""
import argparse,hashlib,json,re,sys
from collections import Counter
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from journal_nlp import morphology,normalize
def main():
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);a=p.parse_args();reports=[]
    for path in sorted((ROOT/'qa/corpus251').glob('nlp-*.jsonl')):
        rows=[json.loads(v) for v in path.read_text(encoding='utf-8').splitlines()];flags=[]
        for row in rows:
            refs={v['ref'] for v in row['messages']}
            if refs!=set(row['allowed_refs']):flags.append(dict(id=row['id'],code='REFERENCE_COVERAGE_REVIEW'))
            for message in row['messages']:
                text=normalize(message['text']);sub=re.search(r'\bчтобы (?:ты|вы)\s+([а-я]+)',text)
                if sub and any(v[2]=='impr' for v in morphology(sub[1])):flags.append(dict(id=row['id'],code='MALFORMED_SUBJUNCTIVE_IMPERATIVE'))
                if re.search(r'\bвчера\b',text) and re.search(r'\b(?:завтра|послезавтра)\b',text):flags.append(dict(id=row['id'],code='MULTIPLE_RELATIVE_DAYS_REVIEW'))
        reports.append(dict(path=path.relative_to(ROOT).as_posix(),sha256=hashlib.sha256(path.read_bytes()).hexdigest(),rows=len(rows),flag_counts=dict(Counter(v['code'] for v in flags)),flagged_rows=len({v['id'] for v in flags}),examples=flags[:60]))
    result=dict(format=2,result='REVIEW_REQUIRED' if any(v['flagged_rows'] for v in reports) else 'NO_HEURISTIC_FLAGS',corpora=reports,labels_modified=False,human_audit='NOT_VERIFIED',reference_llm='NOT_VERIFIED',meaning='Эвристический аудит грамматики/ссылок; не независимая оценка семантического gold. Исторический frozen 280 неизменён.')
    a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_bytes((json.dumps(result,ensure_ascii=False,indent=2)+'\n').encode());print(json.dumps({k:v for k,v in result.items() if k!='corpora'}))
if __name__=='__main__':main()
