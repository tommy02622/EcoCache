import contextlib
from datetime import datetime, timedelta
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from carbon_signal import SignalError
from kpx_signal import KST, FACTORS, STORAGE, UNMAPPED, KpxMixSource, fetch_kpx, parse_kpx
from run_eval import run_eval
from test_carbon_signal import isolated_query

NOW = datetime(2026, 12, 16, 8, 5, tzinfo=KST)


def row(time="2026-12-16 08:00", **updates):
    return {**dict.fromkeys(tuple(FACTORS) + UNMAPPED + STORAGE, "0"),
            "regDate": time, "coal": "500", "nuclearPower": "500", **updates}


def chart(*rows):
    return "<script>var ictArr = " + json.dumps(rows) + "; </script>"


class KpxSignalTests(unittest.TestCase):
    def test_mix_weights_and_coverage_exclude_storage_and_unmapped(self):
        stamp, value, coverage = parse_kpx(chart(row(neweMw="50", essMw="-20", raisingWater="10")))
        self.assertEqual(stamp, NOW - timedelta(minutes=5))
        self.assertEqual(value, 416)
        self.assertAlmostEqual(coverage, 1000 / 1060)

    def test_chart_rejects_conflicting_declarations_and_timestamp(self):
        with self.assertRaisesRegex(SignalError, "invalid_chart"):
            parse_kpx(chart(row()) + chart(row(coal="501")))
        with self.assertRaisesRegex(SignalError, "conflicting_timestamp"):
            parse_kpx(chart(row(), row(coal="501")))
        with self.assertRaisesRegex(SignalError, "invalid_timestamp"):
            parse_kpx(chart(row("2026-12-16 08:02")))

    def test_recent_row_wins_independent_of_order_and_future_fails_closed(self):
        payload = chart(row("2026-12-16 08:10"), row(), {"regDate": "0"})
        meta = KpxMixSource(fetch=lambda: parse_kpx(payload)).decide(when=NOW)[1]
        self.assertEqual((meta["threshold"], meta["status"]), (.90, "future_observation"))

    def test_old_cached_observation_is_not_used(self):
        fetch = Mock(return_value=parse_kpx(chart(row())))
        source = KpxMixSource(fetch=fetch, tick=lambda: 0)
        self.assertEqual(source.decide(when=NOW)[1]["status"], "generation_mix_estimate")
        meta = source.decide(when=NOW + timedelta(minutes=21))[1]
        self.assertEqual((meta["threshold"], meta["status"]), (.90, "stale_observation"))
        self.assertIsNone(meta["estimated_gco2e_per_kwh"])
        fetch.assert_called_once()

    def test_unmapped_fossil_or_unknown_mix_not_silently_zero(self):
        payload = chart(row(oil="200"))
        meta = KpxMixSource(fetch=lambda: parse_kpx(payload)).decide(when=NOW)[1]
        self.assertEqual((meta["threshold"], meta["status"]), (.90, "insufficient_coverage"))

    def test_chart_http_malformed_fields_and_size_fail_closed(self):
        for body, code in ((chart(row(coal=True)).encode(), "invalid_generation"),
                           (chart(row(coal="NaN")).encode(), "invalid_generation"),
                           (b"<html>schema changed</html>", "invalid_chart"),
                           (b" " * (2 * 1024**2 + 1), "response_too_large")):
            with self.subTest(code=code), patch("kpx_signal.build_opener") as opener:
                response = opener.return_value.open.return_value.__enter__.return_value
                response.status, response.read.return_value = 200, body
                with self.assertRaisesRegex(SignalError, code):
                    fetch_kpx()

    def test_source_changes_real_route_and_writes_distinct_provenance(self):
        fetch = Mock(side_effect=[
            parse_kpx(chart(row(coal="450", nuclearPower="550"))),
            parse_kpx(chart(row(coal="570", nuclearPower="430"))),
            SignalError("http_unavailable"),
        ])
        source = KpxMixSource(fetch=fetch, refresh_seconds=0)
        decide = source.decide
        source.decide = lambda **kw: decide(when=NOW, **kw)
        with tempfile.TemporaryDirectory() as tmp, isolated_query() as search, \
                patch("kpx_signal.KpxMixSource", return_value=source), contextlib.redirect_stdout(StringIO()):
            p, log = Path(tmp) / "input.json", Path(tmp) / "out.jsonl"
            p.write_text(json.dumps([{"id": str(i), "query": "same"} for i in range(3)]))
            records = run_eval(p, log, mode="ciasc", carbon_source="kr-kpx-mix")
            written = [json.loads(line)["carbon_policy"] for line in log.read_text().splitlines()]
        self.assertEqual([r["result"]["source"] for r in records], ["documents", "qa_pairs", "documents"])
        self.assertEqual([x["policy"] for x in written], ["adaptive_proxy", "adaptive_proxy", "fixed_fallback"])
        self.assertTrue(all(x["grid"] == "KR" and "estimated_gco2e_per_kwh" in x for x in written))
        self.assertEqual([call.args[1] for call in search.call_args_list],
                         ["qa_pairs", "documents", "qa_pairs", "qa_pairs", "documents"])
