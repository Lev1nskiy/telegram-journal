"""Training-only ablation, validation selection; safe JSON, no pickle, no holdout access."""
import sys,json,time,gzip,hashlib,resource,os
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
from sklearn.pipeline import FeatureUnion,Pipeline
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.svm import LinearSVC
from sklearn.calibration import CalibratedClassifierCV
from sklearn.metrics import precision_recall_fscore_support,average_precision_score,brier_score_loss,confusion_matrix
from journal_nlp import normalize
ROOT=Path(__file__).resolve().parents[1];F=ROOT/'nlp/v3'
rows=[json.loads(v) for v in (F/'dataset-v3.jsonl').read_text().splitlines()]
train=[r for r in rows if r['split']=='train'];val=[r for r in rows if r['split']=='validation']
assert not {r['family'] for r in train}&{r['family'] for r in val}
source=lambda r:r['role']+' '+normalize(r['text'])+' '
x=[source(r) for r in train];y=[int(r['label']=='positive') for r in train];vx=[source(r) for r in val];vy=np.array([r['label']=='positive' for r in val])

def metrics(prob):
 candidates=[]
 for cutoff in (.5,.7,.8,.9,.95,.98,.99):
  p,r,f,_=precision_recall_fscore_support(vy,prob>=cutoff,average='binary',zero_division=0)
  candidates.append(dict(threshold=cutoff,precision=float(p),recall=float(r),f1=float(f)))
 eligible=[v for v in candidates if v['precision']>=.99]
 chosen=max(eligible,key=lambda v:(v['recall'],v['threshold'])) if eligible else max(candidates,key=lambda v:v['f1'])
 return {'grid':candidates,'selected':chosen,'pr_auc':float(average_precision_score(vy,prob)),
         'brier':float(brier_score_loss(vy,prob)),'confusion_matrix':confusion_matrix(vy,prob>=chosen['threshold']).tolist()}

reports=[];models={}
for name,kind,c in [('word_lr','word',1),('char_lr','char',1),('hybrid_lr_c05','hybrid',.5),('hybrid_lr_c1','hybrid',1),('hybrid_lr_c2','hybrid',2),('hybrid_svm_calibrated','svm',1),('morph_hybrid_lr','morph',1)]:
 features=[]
 if kind!='char':features.append(('word',TfidfVectorizer(ngram_range=(1,2),min_df=2,max_features=3000)))
 if kind!='word':features.append(('char',TfidfVectorizer(analyzer='char',ngram_range=(3,5),min_df=2,max_features=6000)))
 classifier=CalibratedClassifierCV(LinearSVC(C=c,random_state=2452),cv=3,method='sigmoid') if kind=='svm' else LogisticRegression(C=c,max_iter=500,class_weight='balanced',random_state=2452)
 m=Pipeline([('features',FeatureUnion(features)),('clf',classifier)])
 if kind=='morph':
  from nlp_features_v3 import feature_text
  current_x=[feature_text(r['text'],r['role']) for r in train];current_vx=[feature_text(r['text'],r['role']) for r in val]
 else:current_x,current_vx=x,vx
 start=time.perf_counter();m.fit(current_x,y);elapsed=time.perf_counter()-start;prob=m.predict_proba(current_vx)[:,1]
 result={'name':name,'training_seconds':elapsed,**metrics(prob)};reports.append(result);models[name]=m;print(name,result['selected'],flush=True)
# Export the best LR as a candidate; deployment is a separate runtime-validation decision.
lrs=[r for r in reports if 'lr' in r['name']];best=max(lrs,key=lambda r:(r['selected']['precision']>=.99,r['selected']['recall'] if r['selected']['precision']>=.99 else r['selected']['f1']))
m=models[best['name']];vectors=[]
for _,v in m.named_steps['features'].transformer_list:
 vectors.append({'analyzer':v.analyzer,'ngram_range':list(v.ngram_range),'vocabulary':{k:int(i) for k,i in v.vocabulary_.items()},'idf':v.idf_.tolist()})
coef=m.named_steps['clf'].coef_[0].tolist();intercept=float(m.named_steps['clf'].intercept_[0])
artifact={'format':1,'classes':['negative','positive'],'coef':[[0.0]*len(coef),coef],'intercept':[0.0,intercept],'vectorizers':vectors,'morph_features':False,'feature_kind':'role_morph_v3' if best['name']=='morph_hybrid_lr' else 'baseline'}
raw=gzip.compress(json.dumps(artifact,separators=(',',':')).encode(),mtime=0)
(F/'actionability-v3.json.gz').write_bytes(raw);(F/'actionability-v3.sha256').write_text(hashlib.sha256(raw).hexdigest()+'\n')
(F/'actionability-v3-threshold.json').write_text(json.dumps({'threshold':best['selected']['threshold'],'model_sha256':hashlib.sha256(raw).hexdigest(),'selected_on':'validation','use':'learned_suggestion_veto_only'},indent=2)+'\n')
report={'format':1,'seed':2452,'train':len(train),'validation':len(val),'test_and_holdout_opened':False,
 'dataset_sha256':hashlib.sha256((F/'dataset-v3.jsonl').read_bytes()).hexdigest(),'experiments':reports,
 'selected_lr':best['name'],'candidate_threshold':best['selected']['threshold'],'candidate_artifact_sha256':hashlib.sha256(raw).hexdigest(),
 'runtime_deployment':'NOT SELECTED; compare full pipeline before changing admission','peak_rss_mib':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024}
(F/'training-report.json').write_text(json.dumps(report,indent=2)+'\n')
# Check pure-Python scorer agrees with the trained LR's probabilities (including binary softmax shape).
from journal_classifier import IntentModel
safe=IntentModel(artifact)
errors=[]
parity_x=[__import__('nlp_features_v3').feature_text(r['text'],r['role']) for r in val[:100]] if best['name']=='morph_hybrid_lr' else vx[:100]
for row,p in zip(val[:100],m.predict_proba(parity_x)[:,1]):
 label,score=safe.predict(normalize(row['text']),row['role']);actual=score if label=='positive' else 1-score;errors.append(abs(actual-float(p)))
assert max(errors,default=0)<1e-8,max(errors)
print('safe_json_parity PASS',flush=True)
