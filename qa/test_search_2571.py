"""Regression tests for Deep Search 2.5.7.1 relevance gate and benchmark."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if sys.platform.startswith("win"):
    from qa.local_qa_2511 import windows_import_compat
    windows_import_compat()

from search_relevance_gate import (
    THRESHOLD, assess, candidate_profile, date_refs, extract_features,
    has_negation, probability, query_profile,
)
from search_intent import rank_query
from search_contracts import parse_query
from qa.search_benchmark_2571 import summarize, verify_frozen

DATA = ROOT / "qa" / "search_2571"


class SearchCorpus2571Test(unittest.TestCase):
    def test_manifest_binds_all_three_splits_and_holdout_meets_minimums(self):
        manifest = json.loads((DATA / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["version"], "2.5.7.1 RC")
        self.assertEqual(set(manifest["splits"]), {"dev", "calibration", "holdout"})
        for name, meta in manifest["splits"].items():
            path = DATA / meta["file"]
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), meta["sha256"])
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["split"], name)
            self.assertTrue(data["synthetic_only"])
            self.assertEqual(len(data["messages"]), meta["counts"]["messages"])
            self.assertEqual(len(data["queries"]), meta["counts"]["queries"])
            self.assertEqual(len({q["text"] for q in data["queries"]}), len(data["queries"]))
            self.assertEqual(len({m["text"] for m in data["messages"]}), len(data["messages"]))
        holdout = json.loads((DATA / "holdout.json").read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(holdout["queries"]), 800)
        self.assertGreaterEqual(sum(not q["answerable"] for q in holdout["queries"]), 300)
        self.assertGreaterEqual(sum(q["answerable"] for q in holdout["queries"]), 500)
        total = sum(meta["counts"]["queries"] for meta in manifest["splits"].values())
        self.assertGreaterEqual(total, 2000)
        self.assertEqual(verify_frozen(DATA / "holdout.json"), manifest["splits"]["holdout"]["sha256"])

    def test_categories_cover_required_minimums(self):
        totals = {}
        for meta in json.loads((DATA / "manifest.json").read_text(encoding="utf-8"))["splits"].values():
            for category, value in meta["counts"]["categories"].items():
                totals[category] = totals.get(category, 0) + value
        minimums = {
            "exact": 250, "morphological": 200, "typo": 200, "paraphrase": 300,
            "context": 200, "dates_numbers_entities": 150, "negation": 100,
            "ambiguous": 100, "negative": 500,
        }
        for category, minimum in minimums.items():
            self.assertGreaterEqual(totals.get(category, 0), minimum, category)

    def test_normal_messages_support_each_gold_query(self):
        calibration = json.loads((DATA / "calibration.json").read_text(encoding="utf-8"))
        messages = {m["id"]: m["text"] for m in calibration["messages"]}
        for query in calibration["queries"]:
            if query["answerable"]:
                self.assertTrue(query["gold"], query["id"])
                for ident in query["gold"]:
                    self.assertIn(ident, messages, query["id"])
            else:
                self.assertEqual(query["gold"], [], query["id"])

    def test_tampered_corpus_rejected_by_verify_frozen(self):
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "holdout.json"
            target.write_text('{"tampered": true}\n', encoding="utf-8")
            with self.assertRaises(SystemExit):
                verify_frozen(target)


class RelevanceGate2571Test(unittest.TestCase):
    def test_relevant_semantic_candidate_accepted(self):
        accepted, decision, score = assess(
            query_profile("Когда приём у стоматолога в клинике «МедСервис»?"),
            "Талон T-6920: приём у стоматолога в клинике «МедСервис» во вторник в пять вечера.",
            0.91)
        self.assertTrue(accepted)
        self.assertEqual(decision, "RELEVANT")
        self.assertGreaterEqual(score, THRESHOLD)

    def test_irrelevant_semantically_close_candidate_rejected(self):
        accepted, decision, score = assess(
            query_profile("Какой пароль от домашнего роутера я придумал в прошлом году?"),
            "Оплата услуги «интернет» для «Вектор» прошла в среду, сумма 540 рублей.",
            0.96)
        self.assertFalse(accepted)
        self.assertIn(decision, ("LOW_CONFIDENCE", "NOT_RELEVANT_DATE_CONFLICT",
                                 "NOT_RELEVANT_ID_CONFLICT"))

    def test_structured_conflicts_are_hard_vetoes(self):
        cases = (
            ("Где получить посылку TR-9999 от «Вектор»?",
             "Посылка TR-1234 от «Вектор» прибыла в кафе на Тверской.", "NOT_RELEVANT_ID_CONFLICT"),
            ("Когда приём у стоматолога в клинике «МедСервис» во вторник?",
             "Талон T-6920: приём у стоматолога в клинике «МедСервис» в четверг.", "NOT_RELEVANT_DATE_CONFLICT"),
            ("Я оплатил услугу «интернет» для «Вектор»?",
             "Оплату услуги «интернет» для «Вектор» я не проводил.", "NOT_RELEVANT_POLARITY"),
        )
        for query, candidate, expected in cases:
            with self.subTest(expected=expected):
                accepted, decision, _ = assess(query_profile(query), candidate, 0.99)
                self.assertFalse(accepted)
                self.assertEqual(decision, expected)

    def test_lexical_protection_still_checks_hard_conflicts(self):
        query = query_profile("Когда приём у стоматолога во вторник?")
        candidate = candidate_profile("Приём у стоматолога в четверг.")
        accepted, decision, _ = assess(query, candidate, 0.0, lexical=True)
        self.assertFalse(accepted)
        self.assertEqual(decision, "NOT_RELEVANT_DATE_CONFLICT")
        accepted, decision, _ = assess(
            query, candidate_profile("Приём у стоматолога во вторник."), 0.0, lexical=True)
        self.assertTrue(accepted)
        self.assertEqual(decision, "RELEVANT_LEXICAL")

    def test_gate_is_bounded_and_robust_for_huge_inputs(self):
        started = time.perf_counter()
        profile = query_profile("купи " + "очень " * 40000 + "хлеб")
        candidate = candidate_profile("шум " * 40000)
        features, vetoes = extract_features(profile, candidate, 0.9)
        self.assertLess(time.perf_counter() - started, 2.0)
        self.assertTrue(all(0.0 <= probability(features) <= 1.0 for _ in [0]))
        self.assertTrue(all(type(value) is bool for value in vetoes.values()))
        self.assertLessEqual(len(profile["text"]), 2000)

    def test_nonfinite_semantic_does_not_bypass_gate(self):
        query = query_profile("Сколько стоит билет на Марс?")
        candidate = "Оплата услуги «интернет» прошла."
        for semantic in (float("nan"), float("inf"), float("-inf"), None, "bad"):
            accepted, _, _ = assess(query, candidate, semantic)
            self.assertFalse(accepted, repr(semantic))

    def test_dates_negation_and_numbers_helpers(self):
        self.assertEqual(date_refs("в следующий вторник"), frozenset({"следующий:вторник"}))
        self.assertNotEqual(date_refs("в следующий вторник"), date_refs("во вторник"))
        self.assertTrue(has_negation("Я не оплачивал интернет"))
        self.assertFalse(has_negation("Не подскажешь, когда встреча?"))
        self.assertIn("tr1234", __import__("search_relevance_gate").codes_and_numbers("TR-1234")[0])

    def test_old_gate_disabled_fixture_semantics_preserved(self):
        # FixtureEncoder spec lacks relevance_gate; old lifecycle proof stays untouched.
        from qa.test_relevance_2511 import RelevanceTest
        suite = unittest.defaultTestLoader.loadTestsFromTestCase(RelevanceTest)
        result = unittest.TestResult()
        suite.run(result)
        self.assertTrue(result.wasSuccessful(), result.failures + result.errors)

    def test_exact_mode_stays_exact_for_mandatory_phrases(self):
        pairs = (
            ("купи хлеб", "Купи хлеб завтра"),
            ("TR-1234", "Посылка TR-1234 прибыла"),
            ("МедСервис", "Клиника «МедСервис»"),
        )
        for query, raw in pairs:
            with self.subTest(query=query):
                self.assertIsNotNone(rank_query(query, raw, raw.casefold(), mode="exact"))
        self.assertIsNone(rank_query("дгоовор", "Забери договор", "забери договор", mode="exact"))
        self.assertIsNone(rank_query("купи хлеб", "Купи молоко", "купи молоко", mode="exact"))

    def test_exact_mandatory_20_scenarios(self):
        pairs = (
            ("Купи хлеб завтра", "Купи хлеб завтра, пожалуйста"),
            ("TR-1234", "Посылка TR-1234 прибыла в пункт выдачи"),
            ("T-6920", "Талон T-6920: приём у стоматолога"),
            ("HM-3000", "Заявка HM-3000 принята мастером"),
            ("VC-4000", "Бронь VC-4000 подтверждена отелем"),
            ("МедСервис", "Клиника «МедСервис» работает до восьми"),
            ("Анной Новиковой", "Встреча с Анной Новиковой назначена на пятницу"),
            ("интернет", "Оплата услуги «интернет» прошла в среду"),
            ("коммунальные услуги", "Оплата коммунальные услуги прошла в четверг"),
            ("ГИБДД", "Штрафы ГИБДД оплачены в понедельник"),
            ("Санкт-Петербург", "Билеты в Санкт-Петербург на субботу"),
            ("14:15", "Поезд отправляется в 14:15 с первого пути"),
            ("5000 рублей", "Перевёл 5000 рублей за уроки"),
            ("кухонный стол", "Купили кухонный стол со скидкой"),
            ("посылка TR-1234", "Посылка TR-1234 ожидает в постамате"),
            ("талон T-6920", "Талон T-6920 лежит в кошельке"),
            ("договор с «Вектор»", "Договор с «Вектор» подписан вчера"),
            ("отель «Альфа»", "Отель «Альфа» подтвердил заезд"),
            ("мастер Пётр", "Мастер Пётр починил холодильник"),
            ("оплата воды", "Оплата воды прошла автоматически"),
        )
        for query, raw in pairs:
            with self.subTest(query=query):
                self.assertIsNotNone(rank_query(query, raw, raw.casefold().replace("ё", "е"),
                                                mode="exact"), query)

    def test_parser_limits_and_validation(self):
        for bad in ("а" * 401, "--exact " + "а" * 201, "--unknown x", "--from 2026-99-99 x"):
            with self.subTest(length=len(bad)), self.assertRaises(ValueError):
                parse_query(11, bad, now=1000)
        self.assertEqual(parse_query(11, "--semantic встреча", now=1000).search_mode, "semantic")


class BenchmarkMetrics2571Test(unittest.TestCase):
    def test_metrics_distinguish_hit_rate_and_recall_with_multi_gold(self):
        results = [
            {"id": "1", "answerable": True, "gold": [1, 2], "hits": [1, 3, 4, 5, 6],
             "seconds": 0.01},
            {"id": "2", "answerable": True, "gold": [3], "hits": [], "seconds": 0.02},
            {"id": "3", "answerable": False, "gold": [], "hits": [], "seconds": 0.03},
            {"id": "4", "answerable": False, "gold": [], "hits": [7], "seconds": 0.04},
        ]
        # Category is needed by summarize; add minimal deterministic rows.
        for row in results:
            row["category"] = "exact" if row["answerable"] else "negative"
            row["negative_kind"] = None
            row["match_reasons"] = []
            row["text"] = "synthetic"
        child = {"results": results, "model_id": "synthetic", "model_load_seconds": 0,
                 "index_seconds": 0, "indexed_documents": 2, "failed_jobs": 0,
                 "process_wall_seconds": 0, "mode": "hybrid", "gate": "on",
                 "expected_documents": 2}
        summary = summarize(child)
        self.assertEqual(summary["hit_rate_at_5"], 0.5)
        self.assertEqual(summary["recall_at_5"], 0.25)  # one of two gold found / 2 positive queries
        self.assertEqual(summary["false_empty_rate"], 0.5)
        self.assertEqual(summary["correct_empty_rate"], 0.5)
        self.assertEqual(summary["false_result_rate"], 0.5)
        self.assertAlmostEqual(summary["returned_result_precision"], 1 / 6, places=6)
        self.assertEqual(summary["quality_gate"], "NO_GO")

    def test_perfect_single_gold_metrics_pass(self):
        results = [{"id": "1", "answerable": True, "gold": [1], "hits": [1],
                    "seconds": 0.01, "category": "paraphrase", "negative_kind": None,
                    "match_reasons": [], "text": "synthetic"},
                   {"id": "2", "answerable": False, "gold": [], "hits": [],
                    "seconds": 0.01, "category": "negative", "negative_kind": "absent_fact",
                    "match_reasons": [], "text": "negative"}]
        child = {"results": results, "model_id": "synthetic", "model_load_seconds": 0,
                 "index_seconds": 0, "indexed_documents": 1, "failed_jobs": 0,
                 "process_wall_seconds": 0, "mode": "hybrid", "gate": "on",
                 "expected_documents": 1}
        summary = summarize(child)
        for key in ("hit_rate_at_5", "recall_at_5", "returned_result_precision",
                    "mrr", "ndcg_at_5", "correct_empty_rate"):
            self.assertEqual(summary[key], 1.0, key)
        self.assertEqual(summary["false_result_rate"], 0.0)
        self.assertEqual(summary["quality_gate"], "PASS")

    def test_performance_summary_gates_required_resources_not_noisy_wall_time(self):
        from qa import benchmark_performance_2571 as perf
        def run(users, seconds, cpu, rss, p95, p99):
            return {
                "users": users,
                "baseline": {"status": "PASS"},
                "candidate": {"status": "PASS"},
                "overhead_percent": {
                    "seconds": seconds, "cpu_seconds": cpu, "peak_rss_mib": rss,
                    "latency_seconds": {"p95": p95, "p99": p99},
                },
            }
        runs = [run(10, 17.58, 4.47, 1.94, -1.59, -1.59),
                run(25, 13.8, -1.83, 0.55, -3.65, -3.5)]
        result, summary = perf.summarize_runs(runs)
        self.assertEqual(result, "PASS")
        self.assertTrue(summary["within_target"])
        self.assertEqual(summary["resource_findings"], [])
        self.assertEqual(summary["max_wall_overhead_percent"], 17.58)
        self.assertTrue(summary["wall_overhead_informational"])
        runs[0]["overhead_percent"]["cpu_seconds"] = 12.0
        result2, summary2 = perf.summarize_runs(runs)
        self.assertEqual(result2, "FAIL")
        self.assertFalse(summary2["within_target"])
        self.assertIn("users=10:cpu_seconds=12.0%", summary2["resource_findings"])


if __name__ == "__main__":
    unittest.main()
