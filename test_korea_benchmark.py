import json
import unittest
from copy import deepcopy

from korea_benchmark import ROOT, DEFAULT, benchmark, check_inputs, route


class KoreaPolicyTest(unittest.TestCase):
    def setUp(self):
        self.ranks = json.loads(DEFAULT.read_bytes())
        self.raw = (ROOT/"test_queries.json").read_bytes()

    def test_saved_results_replay_from_threshold(self):
        saved = json.loads((ROOT/"docs/kpx-run.json").read_bytes())
        report = benchmark(self.ranks, self.raw, saved["signal"]["threshold"])
        self.assertEqual(report, saved["results"])
        self.assertEqual(report["fixed"]["labeled_sources"], 78)
        self.assertEqual(report["fixed"]["topcit"]["correct_abstentions"], 5)

    def test_identical_url_is_one_source_even_with_different_ids(self):
        row = {"docs":[["d",.8]], "qa":[["q",.79]]}
        for url, expected in [("one", "qa_pairs"),("other", "documents")]:
            urls = {"q":"one","d":url}
            self.assertEqual(route(row, "agree", .75, urls)["source"], expected)
            self.assertEqual(route(row, "agree", .9, urls)["source"], "documents")

    def test_rejects_wrong_query_or_invalid_ranking(self):
        with self.assertRaises(ValueError):
            check_inputs(self.ranks, self.raw+b' ')
        for mutate in ("nan", "duplicate", "reversed"):
            data = deepcopy(self.ranks)
            row = data["rows"][0]["qa"]
            if mutate == "nan":
                row[0][1] = float("nan")
            elif mutate == "duplicate":
                row[0] = row[1]
            else:
                row.reverse()
            with self.assertRaises(ValueError):
                check_inputs(data, self.raw)

    def test_fallback_routes_as_fixed(self):
        report = benchmark(self.ranks, self.raw, .90)
        self.assertEqual(report["kpx"], report["fixed"])
