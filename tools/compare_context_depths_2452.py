"""Bounded depth ablation on validation only; no claim of globally optimal depth."""
import json,subprocess,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];output=Path(sys.argv[1]);reports=[]
for depth in (5,10,20,50):
 path=output.with_name('context-depth-'+str(depth)+'.json')
 subprocess.run([sys.executable,str(ROOT/'tools/evaluate_cross_context_v3.py'),'--splits','validation','--limit','240','--depth',str(depth),'--output',str(path)],stdout=subprocess.DEVNULL,check=True)
 r=json.loads(path.read_text());reports.append({k:r[k] for k in ('depth','rows','reference_accuracy','enrichment_precision','enrichment_recall','false_update_rate','latency_seconds','cpu_seconds','peak_rss_mib')})
output.write_text(json.dumps({'runs':reports,'selected':'selective reference matching within configured max50 events /1h, not a larger archive scan','limitations':'Short validation dialogs do not establish an optimal depth for long natural conversations. All depths share controlled source templates; a 50-event cap is a resource limit, not a quality claim.'},indent=2)+'\n')
