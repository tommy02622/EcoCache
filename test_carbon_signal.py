import contextlib
from datetime import datetime, timedelta, timezone
from importlib.util import module_from_spec, spec_from_file_location
from io import StringIO
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from urllib.error import URLError

from carbon_signal import fetch_neso, MAX_BODY, NesoSource, parse_neso, SignalError
from run_eval import run_eval

UTC = timezone.utc
NOW = datetime(2026, 12, 15, 15, 5, tzinfo=UTC)


def payload(actual=375, end=None):
    if end is None:
        end = NOW.replace(minute=0)
    return {"data": [{"from": (end - timedelta(minutes=30)).isoformat(), "to": end.isoformat(),
                      "intensity": {"actual": actual, "forecast": 500}}]}


@contextlib.contextmanager
def isolated_query():
    """Import real cache routing and logging with only external search services stubbed."""
    dummy = SimpleNamespace
    monitor = dummy(from_config=lambda *_: dummy())
    cfg = dummy(TOP_K=5, QA_SIMILARITY_THRESHOLD=.75,
                COLLECTION_QA="qa_pairs", COLLECTION_DOCS="documents")
    stubs = {"torch": dummy(), "qdrant_client": dummy(QdrantClient=object),
             "qdrant_client.models": dummy(FieldCondition=object, Filter=object, MatchValue=object, Range=object),
             "sentence_transformers": dummy(SentenceTransformer=object),
             "config": cfg, "carbon_monitor": dummy(CarbonMonitor=monitor)}
    with patch.dict(sys.modules, stubs):
        spec = spec_from_file_location("ecocache_test_query", Path(__file__).with_name("query.py"))
        query = module_from_spec(spec)
        spec.loader.exec_module(query)
        def lookup(_, collection, **kwargs):
            score = .74 if collection == "qa_pairs" else .9
            return [{"score": score, "payload": {}}], {}
        with patch.dict(sys.modules, {"query": query}), \
                patch.object(query, "_config_snapshot", return_value={}), \
                patch.object(query, "search_with_metrics", side_effect=lookup) as search:
            yield search


class CarbonSignalTests(unittest.TestCase):
    def test_actual_instead_of_forecast_and_zero_allowed(self):
        self.assertEqual(parse_neso(payload()).actual, 375)
        self.assertEqual(parse_neso(payload(0)).actual, 0)
        with self.assertRaisesRegex(SignalError, "no_actual"):
            parse_neso(payload(None))

    def test_reject_values_and_unzoned_timestamp(self):
        for v in (True, "375", float("nan"), -1, 3001, 10**600):
            with self.subTest(v=type(v).__name__), self.assertRaisesRegex(SignalError, "invalid_actual"):
                parse_neso(payload(v))
        row = payload()["data"][0]
        with self.assertRaisesRegex(SignalError, "invalid_timestamp"):
            parse_neso({"data": [{**row, "from": "2026-12-15T14:30"}]})

    def test_future_stale_and_missing_have_visible_fixed_fallback(self):
        for end, actual, reason in (
            (NOW + timedelta(minutes=5), 465, "future_actual"),
            (NOW - timedelta(minutes=46), 465, "stale_actual"),
            (NOW, None, "no_actual"),
        ):
            with self.subTest(reason=reason):
                threshold, meta = NesoSource(fetch=lambda: parse_neso(payload(actual, end))).decide(when=NOW)
                self.assertEqual((threshold, meta["policy"], meta["status"]), (.90, "fixed_fallback", reason))
                self.assertIsNone(meta["intensity_gco2_per_kwh"])

    def test_cached_actual_can_expire_before_refresh(self):
        fetch = Mock(return_value=parse_neso(payload()))
        source = NesoSource(fetch=fetch, tick=lambda: 100)
        self.assertEqual(source.decide(when=NOW)[0], .80)
        self.assertEqual(source.decide(when=NOW.replace(minute=46))[1]["status"], "stale_actual")
        fetch.assert_called_once()

    def test_failed_refresh_does_not_reuse_old_observation(self):
        fetch = Mock(side_effect=[parse_neso(payload()), SignalError("http_unavailable")])
        source = NesoSource(fetch=fetch, tick=iter([0, 60]).__next__)
        self.assertEqual(source.decide(when=NOW)[0], .80)
        self.assertEqual(source.decide(when=NOW)[1]["status"], "http_unavailable")

    def test_transport_error_and_body_limit(self):
        with patch("carbon_signal.build_opener") as opener:
            opener.return_value.open.side_effect = URLError("unavailable")
            with self.assertRaisesRegex(SignalError, "http_unavailable"):
                fetch_neso()
        with patch("carbon_signal.build_opener") as opener:
            response = opener.return_value.open.return_value.__enter__.return_value
            response.status, response.read.return_value = 200, b" " * (MAX_BODY + 1)
            with self.assertRaisesRegex(SignalError, "response_too_large"):
                fetch_neso()
            response.read.assert_called_once_with(MAX_BODY + 1)

    def test_time_changes_actual_query_routing_and_log(self):
        fetch = Mock(side_effect=[parse_neso(payload(375)), parse_neso(payload(465)),
                                  SignalError("http_unavailable")])
        source = NesoSource(fetch=fetch, refresh_seconds=0)
        decide = source.decide
        source.decide = lambda **kw: decide(when=NOW, **kw)
        with tempfile.TemporaryDirectory() as tmp, isolated_query() as search, \
                patch("carbon_signal.NesoSource", return_value=source), contextlib.redirect_stdout(StringIO()):
            p, log = Path(tmp)/"input.json", Path(tmp)/"out.jsonl"
            p.write_text(json.dumps([{"id": str(i), "query": "same"} for i in range(3)]))
            records = run_eval(p, log, mode="ciasc", carbon_source="gb-neso")
            written = [json.loads(line) for line in log.read_text().splitlines()]
        self.assertEqual([(r["threshold"], r["result"]["source"]) for r in records],
                         [(.80, "documents"), (.71, "qa_pairs"), (.90, "documents")])
        self.assertEqual([row["carbon_policy"]["status"] for row in written],
                         ["actual", "actual", "http_unavailable"])
        self.assertTrue(all(row["carbon_policy"]["grid"] == "GB" for row in written))
        self.assertEqual([call.args[1] for call in search.call_args_list],
                         ["qa_pairs", "documents", "qa_pairs", "qa_pairs", "documents"])

    def test_neso_is_opt_in(self):
        with isolated_query(), patch("carbon_signal.NesoSource") as provider:
            with self.assertRaises(ValueError):
                run_eval(Path("absent"), Path("absent"), mode="b2", carbon_source="gb-neso")
            provider.assert_not_called()


if __name__ == "__main__":
    unittest.main()
