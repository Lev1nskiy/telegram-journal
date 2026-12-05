"""Отказ экспериментального LLM до изменений и защита ручного установщика."""
import copy,json,unittest,sqlite3,tempfile
from pathlib import Path
from unittest.mock import patch
from ops.install_intelligence_251 import selection

ROOT=Path(__file__).resolve().parents[1]


class ReleaseTest(unittest.TestCase):
    def test_no_model_is_silently_selected(self):
        registry=json.loads((ROOT/'intelligence_models.json').read_text())
        self.assertIsNone(registry['selected'])
        with self.assertRaisesRegex(ValueError,'MODEL_SELECTION_NOT_VERIFIED'):selection(registry)
    def test_forged_status_without_evidence_cannot_install(self):
        registry=json.loads((ROOT/'intelligence_models.json').read_text());registry['selected']=registry['models'][0]['id'];registry['models'][0]['status']='SHADOW_VALIDATED'
        with self.assertRaisesRegex(ValueError,'INSTALLATION_GATES_NOT_VERIFIED'):selection(registry)
    def test_main_install_never_installs_llm_or_announces_release(self):
        shell=(ROOT/'ops/install_candidate.sh').read_text()
        self.assertNotIn('install_intelligence_251.py',shell);self.assertNotIn('announcement=()',shell)
        self.assertIn('announcement=(--no-announcement)',shell);self.assertIn('baseline_2_5_1_1.sha256',shell)
    def test_sidecar_has_no_archive_or_network_access(self):
        unit=(ROOT/'ops/telegram-journal-llm.service').read_text()
        for line in ('User=journal-llm','RestrictAddressFamilies=AF_UNIX','ProtectHome=yes','ProtectSystem=strict','MemoryMax=1536M','MemorySwapMax=0','CPUQuota=100%','InaccessiblePaths=-/opt/telegram-journal'):
            self.assertIn(line,unit)
    def test_rollback_keeps_unknown_delivery_and_refuses_before_any_mutation(self):
        from ops.prepare_rollback_251 import prepare
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'journal-99.sqlite3'
            db=sqlite3.connect(path);db.execute('CREATE TABLE jr_sends(id INTEGER PRIMARY KEY,state TEXT,run TEXT,updated REAL)')
            db.execute("INSERT INTO jr_sends VALUES(1,'UNKNOWN','synthetic',1)");db.commit();db.close()
            with patch('ops.prepare_rollback_251.databases',return_value=[(path,'99')]),self.assertRaisesRegex(ValueError,'ROLLBACK_BLOCKED_UNKNOWN_DELIVERY'):
                prepare(Path(folder),'2.5.0.3 RC')
            db=sqlite3.connect(path)
            try:self.assertEqual(db.execute('SELECT state FROM jr_sends').fetchone(),('UNKNOWN',))
            finally:db.close()
