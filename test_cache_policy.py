import json
import unittest
import tempfile
import sys
from contextlib import redirect_stdout
from io import StringIO
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import Mock, patch

from run_eval import run_eval

from cache_policy import adaptive_threshold, route_retrieval
from carbon_optimizer import CarbonAdaptiveOptimizer
from replay_cache_policy import replay


class CachePolicyTests(unittest.TestCase):
    def test_no_cache_does_not_invoke_qa(self):
        qa = Mock(side_effect=AssertionError("QA should not run"))
        docs = Mock(return_value=([{"doc_id": "A"}], {}))
        result = route_retrieval(qa, docs, threshold=None, cache_enabled=False)
        qa.assert_not_called()
        docs.assert_called_once_with()
        self.assertEqual(result["source"], "documents")

    def test_exact_threshold_hits_without_document_call(self):
        docs = Mock(side_effect=AssertionError("documents should not run"))
        result = route_retrieval(lambda: ([{"score": 0.90}], {}), docs, threshold=0.90)
        docs.assert_not_called()
        self.assertEqual(result["source"], "qa_pairs")

    def test_missing_and_nonfinite_scores_fall_back(self):
        for rows in ([], [{"score": float("nan")}], [{"score": 0.89}]):
            with self.subTest(rows=rows):
                docs = Mock(return_value=([], {}))
                result = route_retrieval(lambda: (rows, {}), docs, threshold=0.90)
                docs.assert_called_once_with()
                self.assertEqual(result["source"], "documents")

    def test_explicit_alpha_and_no_threshold_drift(self):
        opt = CarbonAdaptiveOptimizer()
        self.assertEqual(opt.get_adaptive_threshold(ci=400, alpha=0.15), 0.775)
        self.assertEqual(opt.get_adaptive_threshold(ci=400, alpha=0.50), 0.8333)
        opt.get_adaptive_threshold(ci=500, alpha=0.50)
        self.assertEqual(opt.get_adaptive_threshold(ci=400, alpha=0.15), 0.775)

    def test_bounds(self):
        self.assertEqual(adaptive_threshold(600, alpha=1), 0.70)
        self.assertEqual(adaptive_threshold(300, alpha=1), 0.95)
        with self.assertRaises(ValueError):
            adaptive_threshold(400, alpha=-1)

    def test_live_runner_passes_explicit_policy_and_has_no_global_write(self):
        rag = Mock(return_value={"source": "documents", "results": [],
                                 "qa_top1_score": None, "metrics": {}})
        fake_query = SimpleNamespace(log_result=Mock(), rag_search=rag)
        fixed_clock = Mock(return_value=Mock(
            get_current_ci=Mock(return_value=400),
            get_adaptive_threshold=CarbonAdaptiveOptimizer().get_adaptive_threshold,
        ))
        with tempfile.TemporaryDirectory() as tmp, \
                patch.dict(sys.modules, {"query": fake_query}), \
                patch("carbon_optimizer.get_optimizer", fixed_clock), redirect_stdout(StringIO()):
            path = Path(tmp) / "labels.json"
            path.write_text(json.dumps([{"id": "1", "query": "A"}, {"id": "2", "query": "B"}]))
            run_eval(path, Path(tmp) / "unused.log", mode="b1")
            run_eval(path, Path(tmp) / "unused.log", mode="ciasc", alpha=0.50)
        expected = [
            (("A",), {"threshold": None, "cache_enabled": False}),
            (("B",), {"threshold": None, "cache_enabled": False}),
            (("A",), {"threshold": 0.8333, "cache_enabled": True}),
            (("B",), {"threshold": 0.8333, "cache_enabled": True}),
        ]
        self.assertEqual([(c.args, c.kwargs) for c in rag.call_args_list], expected)

    def test_versioned_replay(self):
        path = Path(__file__).with_name("fixtures") / "cache-policy-v1.json"
        policies = replay(json.loads(path.read_text()))["policies"]
        self.assertEqual(policies["no_cache"]["qa_lookups"], 0)
        self.assertGreater(policies["adaptive"]["cache_hits"], policies["fixed"]["cache_hits"])
        self.assertIn("entity-swap", policies["adaptive"]["false_cache_hit_ids"])
        self.assertNotIn("entity-swap", policies["fixed"]["false_cache_hit_ids"])
        self.assertTrue(all(p["cases"] == 12 for p in policies.values()))


if __name__ == "__main__":
    unittest.main()
