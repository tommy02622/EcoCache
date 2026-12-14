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

    @staticmethod
    def notice(title, text, doc_id):
        return {"doc_id": doc_id, "meta": {"title": title},
                "source": {"url": f"https://example.invalid/{doc_id}"},
                "content": {"raw_text": text}}

    def test_specific_notice_outranks_better_matching_annual_schedule(self):
        query = "TOPCIT 25회 시험 날짜 일정 언제"
        annual = self.notice(
            "TOPCIT 연간 시험 날짜 일정 언제", "단체 접수일자\n|제25회|2026.4.1~4.9|2026.05.20|", "annual")
        round_notice = self.notice("TOPCIT 제25회 장학 안내", "평가일정: 2026.05.16", "round")
        engine = Retriever([annual, round_notice], [query])
        for mode in ("no_cache", "fixed", "adaptive"):
            with self.subTest(mode=mode):
                row = engine.search(query, mode=mode, ci=500)
                self.assertEqual(row["answer"]["citation"], "round")
                self.assertEqual(row["answer"]["date"], "2026-05-16")
                self.assertEqual(row["answer"]["source_kind"], "round_notice")

    def test_conflicting_round_notices_cannot_seed_or_bypass_abstention(self):
        q = "TOPCIT 25회 시험 날짜"
        sources = [
            self.notice("TOPCIT 25회 시험 날짜", "평가일정: 2026.05.20", "round-a"),
            self.notice("TOPCIT 제25회 별도 공지", "평가일정: 2026.05.16", "round-b"),
            self.notice("TOPCIT 연간", "단체 접수일자\n|제25회|2026.4.1~4.9|2026.05.20|", "annual"),
        ]
        for docs in (sources, list(reversed(sources))):
            engine = Retriever(docs, [q])
            for mode in ("no_cache", "fixed", "adaptive"):
                with self.subTest(mode=mode):
                    row = engine.search(q, mode=mode, ci=500)
                    self.assertIsNone(row["answer"])
                    self.assertEqual(row["source"], "documents")

    def test_agreeing_round_sources_are_not_conflicts(self):
        q = "TOPCIT 25회 시험 날짜"
        docs = [self.notice("TOPCIT 제25회 시험", "평가일정: 2026.05.16", x)
                for x in ("r-a", "r-b")]
        self.assertEqual(Retriever(docs, [q]).search(q, mode="fixed")["answer"]["date"], "2026-05-16")

    def test_frozen_unseen_all_modes(self):
        rows = evaluate(self.engine, self.fixture["unseen"])
        for mode, row in rows.items():
            with self.subTest(mode=mode):
                self.assertEqual(row["cases"], 14)
                self.assertEqual(row["correct"], 14, row["failures"])
                self.assertEqual(row["false_reuse"], [])
        self.assertEqual(rows["no_cache"]["qa_lookups"], 0)
        self.assertGreater(rows["adaptive"]["cache_hits"], 0)
