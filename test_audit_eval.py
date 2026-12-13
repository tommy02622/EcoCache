import unittest

from audit_eval import audit


def case(q, source, docs):
    return {"id": q, "query": q, "expected_source": source, "expected_doc_ids": docs}


def row(q, source, results):
    return {"query": q, "source": source, "results": results}


class AuditTests(unittest.TestCase):
    def test_uses_rank_and_excludes_either_from_route_denominator(self):
        report = audit(
            [case("A", "documents", ["answer"]), case("B", "either", ["answer"])],
            [row("A", "documents", [{"doc_id": "other"}, {"doc_id": "answer"}]),
             row("B", "qa_pairs", [{"source_doc_id": "answer"}])],
        )
        self.assertEqual(report["route_accuracy"], {"hits": 1, "total": 1, "rate": 1})
        self.assertEqual(report["document_hit_at_k"]["hits"], 2)
        self.assertEqual(report["mrr_at_k"], 0.75)

    def test_negative_examples_and_k(self):
        report = audit(
            [case("A", "qa_pairs", ["answer"]), case("B", "documents", ["answer"])],
            [row("A", "documents", [{"doc_id": "other"}, {"doc_id": "answer"}]),
             row("B", "documents", [])], k=1,
        )
        self.assertEqual(report["document_hit_at_k"]["hits"], 0)
        self.assertEqual(report["route_accuracy"]["hits"], 1)
        self.assertEqual(len(report["failures"]), 3)

    def test_missing_run_is_not_zero_percent_accuracy(self):
        report = audit([case("A", "documents", ["answer"])],
                       [row("other", "documents", [])])
        self.assertEqual(report["coverage"]["hits"], 0)
        self.assertIsNone(report["route_accuracy"]["rate"])
        self.assertEqual(report["extra_log_queries"], 1)

    def test_legacy_cache_log_cannot_use_qa_id_as_doc_id(self):
        report = audit([case("A", "qa_pairs", ["answer"])],
                       [row("A", "qa_pairs", [{"qa_id": "answer"}])])
        self.assertEqual(report["unscorable_document_ids"], ["A"])
        self.assertIsNone(report["document_hit_at_k"]["rate"])

    def test_duplicate_run_rows_are_rejected(self):
        entry = row("A", "documents", [])
        with self.assertRaisesRegex(ValueError, "duplicate query"):
            audit([case("A", "documents", [])], [entry, entry])


if __name__ == "__main__":
    unittest.main()
