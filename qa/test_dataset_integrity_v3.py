"""Synthetic dataset/model provenance and bounded parsing checks."""
import gzip,hashlib,json,re,unittest
from pathlib import Path
from collections import defaultdict
from journal_classifier import IntentModel,actionability_model
from memory_multitask import segments
ROOT=Path(__file__).resolve().parents[1]/'nlp/v3'

class DatasetV3Test(unittest.TestCase):
 def test_frozen_hashes_unique_rows_and_group_disjoint_splits(self):
  card=json.loads((ROOT/'dataset-card.json').read_text());rows=[]
  for name,key in [('dataset-v3.jsonl','dataset_sha256'),('holdout-v3.jsonl','holdout_sha256')]:
   raw=(ROOT/name).read_bytes();self.assertEqual(hashlib.sha256(raw).hexdigest(),card[key]);rows.extend(json.loads(v) for v in raw.decode().splitlines())
  self.assertEqual(len(rows),card['rows']);seen=set();families=defaultdict(set)
  for r in rows:
   canonical=(re.sub(r'\W+',' ',r['text'].lower().replace('ё','е')).strip(),r['role'])
   self.assertNotIn(canonical,seen);seen.add(canonical);families[r['family']].add(r['split'])
   self.assertEqual(r['expected_count']>0,r['label']=='positive')
   self.assertEqual(r['context_dependency'],bool(r['messages']))
  self.assertTrue(all(len(v)==1 for v in families.values()))

 def test_multitask_gold_offsets_counts_and_independent_hash(self):
  raw=(ROOT/'multitask-v3.jsonl').read_bytes();card=json.loads((ROOT/'multitask-card.json').read_text())
  self.assertEqual(hashlib.sha256(raw).hexdigest(),card['sha256']);rows=[json.loads(v) for v in raw.decode().splitlines()]
  self.assertEqual(len(rows),card['rows']);families=defaultdict(set)
  for r in rows:
   families[r['family']].add(r['split']);self.assertEqual(len(r['actions']),r['expected_count'])
   for action in r['actions']:
    self.assertEqual(r['text'][action['start']:action['end']],action['text'])
    if r['ambiguous_binding']:self.assertIsNone(action['expected_due'])
  self.assertTrue(all(len(v)==1 for v in families.values()))

 def test_safe_model_checksum_features_and_case(self):
  m,threshold=actionability_model();self.assertGreaterEqual(threshold,.5)
  self.assertEqual(m.classes,['negative','positive'])
  for text in ('Проверь рабочий сервер','Может, завтра проверю сервер'):
   label,score=m.predict(text,'peer');upper=m.predict(text.upper(),'peer')
   self.assertEqual(label,upper[0]);self.assertAlmostEqual(score,upper[1],places=12)
  with self.assertRaises(ValueError):IntentModel({'format':99})

 def test_boundaries_preserve_source_for_short_independent_actions(self):
  text='Купи продукты, отправь отчёт завтра в 15:00, оплати интернет'
  for s in segments(text):self.assertEqual(text[s.start:s.end],s.text)
  self.assertEqual(segments('а'*6001),[])

if __name__=='__main__':unittest.main()
