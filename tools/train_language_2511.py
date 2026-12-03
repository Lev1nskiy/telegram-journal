"""Синтетический contrastive corpus; split по исходной фразе, safe JSON inference.

Исторический frozen holdout 2.5.1 не читается. Модель только отклоняет
необязательные кандидаты; разрешения, роль и явные напоминания определяют правила.
"""
import gzip, hashlib, json, random, sys, time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.pipeline import FeatureUnion, Pipeline
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import precision_recall_fscore_support,confusion_matrix
from journal_classifier import IntentModel
from journal_nlp import normalize

# Размечено автором набора по смыслу, не ответами оцениваемой модели.
CARE='''Одевайся теплее|Оденься потеплее|Береги себя|Не мёрзни|Отдыхай побольше|Высыпайся|Не перегружай себя|Побереги здоровье|Кушай хорошо|Не волнуйся|Не переживай|Носи шапку|Пей больше воды|Смотри не простудись|Укутывайся хорошенько|Не забывай отдыхать|Не работай слишком много|Хорошенько отдохни|Не засиживайся допоздна|Держи ноги в тепле|Питайся нормально|Побольше гуляй|Не нервничай|Будь осторожнее|Спи крепко|Возьми себя в руки|Полегче с нагрузкой|Не падай духом|Держись|Не грусти'''.split('|')
IDIOM='''Купи себе мозги|Включи голову|Убейся об стену|Закатай губу|Губу раскатай|Ищи дурака|Провались сквозь землю|Не морочь голову|Не пудри мне мозги|Катись колбаской|Иди лесом|Засунь своё мнение подальше|Сходи проветрись|Проснись уже|Не смеши мои тапочки|Держи карман шире|Поищи совесть|Протри глаза|Выбрось это из головы|Не вешай мне лапшу|Перестань нести чушь|Отвали от меня|Уйди с глаз моих|Прикуси язык'''.split('|')
REAL='''Купи молоко|Пришли документы|Подготовь отчёт|Сделай презентацию|Забери заказ|Одень ребёнка к восьми|Купи мозги для учебного макета|Включи компьютер|Открой файл|Проверь сервер|Перепаяй деталь|Позвони маме|Согласуй договор|Прополощи фильтр|Забронируй билеты|Забери шапку из гардероба|Держи дверь открытой для курьера|Напиши письмо|Сохрани резервную копию|Распечатай заявление|Передай справку|Отправь квитанцию|Оплати интернет|Замени пароль|Привези воду для офиса|Разберись с ошибкой|Созвонись с мастером|Закрой окно в кабинете|Закажи ужин на троих|Уточни адрес'''.split('|')
ORDINARY='''Хорошего рабочего дня, солнце|Завтра будет холодно|Какая прекрасная погода|Ты уже отправил письмо?|Когда закончится встреча?|Он обещал привезти бумаги|Просто обсуждаем варианты|Если бы ты сделал отчёт|Спасибо за помощь|Желаю хороших выходных|Я бы на твоём месте позвонил|Не помню, что обсуждали|Вот бы увидеть море|Нам бы встретиться когда-нибудь|Мы сейчас работаем|Мы уже едем|Вчера забрали заказ|Срок пока неизвестен|Да, конечно, сейчас побегу спасать весь мир|Хоть убей, не помню'''.split('|')
REAL+=['Убей уже этот баг','Убей зависший процесс','Прибей тестовую сессию','Разнеси расходы по категориям','Сходи проверь сервер','Отвали старую штукатурку от стены','Выбрось старый фильтр','Включи голову робота на стенде']

def digest(v):return hashlib.sha256(v.encode()).hexdigest()
def write(p,v):p.write_bytes((json.dumps(v,ensure_ascii=False,indent=2)+'\n').encode())
def main():
 out=ROOT/'nlp/v4';out.mkdir(exist_ok=True);rows=[]
 for category,phrases in [('care',CARE),('idiom',IDIOM),('request',REAL),('ordinary',ORDINARY)]:
  for phrase in phrases:
   family=category+':'+digest(normalize(phrase))[:12]
   bucket=int(digest(family)[:8],16)%10
   split='train' if bucket<6 else 'validation' if bucket<8 else 'test'
   for prefix in ('','Слушай, ','Ну, ','Пожалуйста, ','Блять, '):
    for suffix in ('',' завтра',' сегодня вечером'):
     for role in ('owner','peer'):
      rows.append(dict(id=digest(family+prefix+suffix+role)[:20],family=family,split=split,text=prefix+phrase+suffix,role=role,label='positive' if category=='request' and role=='peer' else 'negative',category=category,annotation='author_semantic_label'))
   # Один и тот же предмет заботы становится действием по явному поручению.
   if category=='care':
    for role in ('owner','peer'):
     for prefix in ('Напомни мне завтра: ','Я прошу тебя: '):
      rows.append(dict(id=digest(family+prefix+role)[:20],family=family,split=split,text=prefix+phrase,role=role,label='positive' if prefix.startswith('Напомни') or role=='peer' else 'negative',category='explicit_care_request',annotation='author_semantic_label'))
 (out/'conversational-v4.jsonl').write_bytes(('\n'.join(json.dumps(v,ensure_ascii=False,sort_keys=True) for v in rows)+'\n').encode())
 # Только train предыдущего набора; ни test, ни validation не переназначаются.
 old=[json.loads(v) for v in (ROOT/'nlp/v3/dataset-v3.jsonl').read_text(encoding='utf-8').splitlines()]
 old=[v for v in old if v['split']=='train' and not v.get('context_dependency')]
 random.Random(2511).shuffle(old);old=old[:6000]
 train=[v for v in rows if v['split']=='train'];val=[v for v in rows if v['split']=='validation']
 assert not {v['family'] for v in train}&{v['family'] for v in rows if v['split']!='train'}
 source=lambda v:(v['role']+' '+normalize(v['text'])+' ').lower()
 features=FeatureUnion([('word',TfidfVectorizer(ngram_range=(1,2),max_features=5000)),('char',TfidfVectorizer(analyzer='char',ngram_range=(3,5),min_df=2,max_features=9000))])
 m=Pipeline([('features',features),('clf',LogisticRegression(C=4,max_iter=500,class_weight='balanced',random_state=2511))])
 start=time.perf_counter();m.fit([source(v) for v in old+train],[v['label']=='positive' for v in old+train],clf__sample_weight=np.array([1]*len(old)+[8]*len(train)))
 vectors=[]
 for _,v in m.named_steps['features'].transformer_list:
  vectors.append(dict(analyzer=v.analyzer,ngram_range=list(v.ngram_range),vocabulary={k:int(i) for k,i in v.vocabulary_.items()},idf=v.idf_.tolist()))
 coef=m.named_steps['clf'].coef_[0].tolist();artifact=dict(format=1,classes=['negative','positive'],coef=[[0.0]*len(coef),coef],intercept=[0.0,float(m.named_steps['clf'].intercept_[0])],vectorizers=vectors,morph_features=False,feature_kind='baseline')
 raw=gzip.compress(json.dumps(artifact,separators=(',',':')).encode(),mtime=0);sha=hashlib.sha256(raw).hexdigest();safe=IntentModel(artifact)
 def score(v):
  label,prob=safe.predict(normalize(v['text']),v['role']);return prob if label=='negative' else 1-prob
 probabilities=[score(v) for v in val]
 import re
 # Явные напоминания не участвуют в калибровке veto: они защищены приложением.
 positive=[v['label']=='positive' for v in val]
 protected=[bool(re.search(r'\b(?:напомни|напомните|не забудь|не забудьте|я прошу|я поручаю)\b',normalize(v['text']))) for v in val]
 grid=[]
 for cutoff in (.8,.85,.9,.92,.95,.97,.99):
  fp=sum(p>=cutoff and gold and not bypass for p,gold,bypass in zip(probabilities,positive,protected));neg=sum(not gold and not bypass for gold,bypass in zip(positive,protected))
  grid.append(dict(veto_threshold=cutoff,positive_false_veto=fp,positive_count=sum(gold and not bypass for gold,bypass in zip(positive,protected)),negative_coverage=sum(p>=cutoff and not gold and not bypass for p,gold,bypass in zip(probabilities,positive,protected))/max(1,neg)))
 eligible=[v for v in grid if v['positive_false_veto']==0]
 selected=max(eligible,key=lambda v:(v['negative_coverage'],v['veto_threshold'])) if eligible else dict(veto_threshold=.99)
 cutoff=selected['veto_threshold'];observations=[]
 # Порог уже зафиксирован по validation; test используется один раз для отчёта.
 for v in rows:
  if v['split']=='train':continue
  prob=score(v);observations.append(dict(id=v['id'],family=v['family'],split=v['split'],category=v['category'],expected=v['label'],negative_probability=prob,veto=prob>=cutoff))
 errors=[abs(score(v)-(1-float(p))) for v,p in zip(val[:100],m.predict_proba([source(v) for v in val[:100]])[:,1])]
 assert max(errors,default=0)<1e-8
 (out/'conversation-v4.json.gz').write_bytes(raw);(out/'conversation-v4.sha256').write_bytes((sha+'\n').encode())
 write(out/'conversation-v4-metadata.json',dict(format=1,model_sha256=sha,threshold=cutoff,use='negative_veto_only',dataset_sha256=hashlib.sha256((out/'conversational-v4.jsonl').read_bytes()).hexdigest(),historical_frozen_holdout_opened=False))
 write(out/'training-report.json',dict(format=1,seed=2511,training_seconds=time.perf_counter()-start,old_training_rows=len(old),new_training_rows=len(train),validation_rows=len(val),selection_grid=grid,selected=selected,safe_inference_max_error=max(errors),observations=observations,independent_human_audit=False,limitations='Синтетический набор одного автора; не доказательство понимания произвольного диалога.'))
 print(json.dumps(dict(model_sha256=sha,selected=selected,parity=max(errors),test_false_veto=sum(v['veto'] and v['expected']=='positive' and v['split']=='test' for v in observations)),ensure_ascii=False))
if __name__=='__main__':main()
