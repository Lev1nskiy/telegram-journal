"""Structural and sampled near-duplicate audit; never changes frozen labels."""
import argparse,collections,hashlib,json,re,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);a=p.parse_args()
from rapidfuzz import fuzz,process
report={'synthetic_only':True,'versions':{}}
for version,paths in [('v2',['nlp/v2/dataset-v2.jsonl']),('v3',['nlp/v3/dataset-v3.jsonl','nlp/v3/holdout-v3.jsonl'])]:
 rows=[json.loads(v) for path in paths for v in (ROOT/path).read_text().splitlines()];groups=collections.defaultdict(list);families=collections.defaultdict(set)
 for r in rows:
  key=(re.sub(r'\W+',' ',r['text'].lower().replace('ё','е')).strip(),r['role']);groups[key].append(r);families[r['family']].add(r['split'])
 conflicts=sum(len({r['label'] for r in values})>1 for values in groups.values());cross=sum(len({r['split'] for r in values})>1 for values in groups.values())
 near={};train=[r for r in rows if r['split']=='train']
 for role in ('owner','peer'):
  choices=[r['text'].lower().replace('ё','е') for r in train if r['role']==role]
  sample=[r for r in rows if r['split'] in ('test','holdout') and r['role']==role][:200]
  scores=[process.extractOne(r['text'].lower().replace('ё','е'),choices,scorer=fuzz.ratio)[1] for r in sample]
  near[role]={'sampled_eval_rows':len(scores),'nearest_train_ratio_ge95':sum(v>=95 for v in scores),'nearest_train_ratio_ge90':sum(v>=90 for v in scores)}
 report['versions'][version]={'rows':len(rows),'labels':dict(collections.Counter(r['label'] for r in rows)),'splits':dict(collections.Counter(r['split'] for r in rows)),
  'duplicate_rows':sum(len(v)-1 for v in groups.values()),'conflicting_label_groups':conflicts,'exact_cross_split_groups':cross,
  'families':len(families),'cross_split_families':sum(len(v)>1 for v in families.values()),'near_duplicate_sample':near,
  'hashes':{path:hashlib.sha256((ROOT/path).read_bytes()).hexdigest() for path in paths}}
report['semantic_audit']={'v2_confirmed_example':'joint_invitation action label says download while utterance proposes a call; inherited V2 not relabelled silently',
 'v3_policy':'slot-authored action/role labels, 48 recurring frames; family-disjoint patterns but not lexical independence. 216 ordinary-chat rows is sparse. Neither row count nor perfect development F1 establishes live quality.',
 'multitask':'Separate structured gold, 12484 controlled scenarios; object/goal controls only 4. Exact character-boundary F1 not measured.'}
a.output.write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report,indent=2))
