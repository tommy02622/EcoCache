import json
import unittest

from topcit_snapshot import CASE_FILE, SNAPSHOT, Retriever, evaluate


class SnapshotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = json.loads(CASE_FILE.read_text(encoding="utf-8"))
        cls.engine = Retriever(json.loads(SNAPSHOT.read_text(encoding="utf-8")), cls.fixture["cache_seeds"])

    def test_evidence_and_citation(self):
        for round_, suffix, expected, provisional, article in (
            (25, "단체 신청 마감일", "2026-04-08", False, "179410"),
            (26, "단체 신청 마감일", "2026-09-04", True, "171821"),
            (25, "시험 날짜", "2026-05-16", False, "179410"),
        ):
            with self.subTest(round=round_, suffix=suffix):
                answer = self.engine.search(f"TOPCIT {round_}회 {suffix}")["answer"]
                self.assertEqual(answer["date"], expected)
                self.assertEqual(answer["round"], round_)
                self.assertEqual(answer["provisional"], provisional)
                self.assertTrue(answer["url"].endswith(f"/{article}/artclView.do"))

    def test_cross_round_and_field_cache_miss(self):
        for query in ("TOPCIT 27회 단체 신청 마감", "TOPCIT 25회 개인 접수 마감",
                      "TOPCIT 25회 단체접수 보증금 납부일"):
            row = self.engine.search(query, mode="adaptive", ci=500)
            self.assertEqual(row["source"], "documents")
            self.assertIsNone(row["answer"])

    def test_frozen_unseen_all_modes(self):
        rows = evaluate(self.engine, self.fixture["unseen"])
        for mode, row in rows.items():
            with self.subTest(mode=mode):
                self.assertEqual(row["cases"], 14)
                self.assertEqual(row["correct"], 14, row["failures"])
                self.assertEqual(row["false_reuse"], [])
        self.assertEqual(rows["no_cache"]["qa_lookups"], 0)
        self.assertGreater(rows["adaptive"]["cache_hits"], 0)
