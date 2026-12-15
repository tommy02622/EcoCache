"""Opt-in live KPX generation-mix proxy, not a measured emissions feed."""
import json
import math
import re
from datetime import datetime, timedelta, timezone
from http.client import HTTPException
from time import monotonic
from urllib.error import URLError
from urllib.request import Request, build_opener

from cache_policy import adaptive_threshold
from carbon_signal import SignalError, _NoRedirect

KPX_URL = "https://new.kpx.or.kr/powerSource.es?device=chart&mid=a10606030000"
KST = timezone(timedelta(hours=9))
MAX_BODY = 2 * 1024 * 1024
MAX_AGE = timedelta(minutes=20)
MIN_COVERAGE = .90
# IPCC AR5 WGIII Table A.III.2 lifecycle medians (gCO2e/kWh).
FACTORS = {"coal": 820, "localCoal": 820, "gas": 490, "nuclearPower": 12,
           "waterPower": 24, "windPower": 11, "sunlight": 48}
UNMAPPED = ("oil", "neweMw", "reneweMw")
STORAGE = ("essMw", "raisingWater")
SCHEMA = re.compile(r"\bvar\s+ictArr\s*=\s*(?=\[)")


def parse_kpx(html):
    """Read inert JSON from the chart; never execute script code."""
    rows = None
    for marker in SCHEMA.finditer(html):
        candidate, end = json.JSONDecoder().raw_decode(html, marker.end())
        if (not isinstance(candidate, list) or not 1 <= len(candidate) <= 300
                or not html[end:].lstrip().startswith(";")
                or (rows is not None and rows != candidate)):
            raise SignalError("invalid_chart")
        rows = candidate
    if not rows:
        raise SignalError("invalid_chart")
    by_time = {}
    for row in rows:
        time = row["regDate"]
        if time == "0":
            continue
        stamp = datetime.strptime(time, "%Y-%m-%d %H:%M").replace(tzinfo=KST)
        if stamp.minute % 5 or stamp.strftime("%Y-%m-%d %H:%M") != time:
            raise SignalError("invalid_timestamp")
        fields = tuple(FACTORS) + UNMAPPED + STORAGE
        raw = [row[k] for k in fields]
        if any(type(value) not in (int, float, str) for value in raw):
            raise SignalError("invalid_generation")
        mw = dict(zip(fields, map(float, raw)))
        if any(not math.isfinite(value) or abs(value) > 120_000
               or (key not in STORAGE and value < 0) for key, value in mw.items()):
            raise SignalError("invalid_generation")
        if stamp in by_time and by_time[stamp] != mw:
            raise SignalError("conflicting_timestamp")
        by_time[stamp] = mw
    if not by_time:
        raise SignalError("no_observation")
    stamp = max(by_time)
    mw = by_time[stamp]
    covered = sum(mw[key] for key in FACTORS)
    total = covered + sum(max(mw[key], 0) for key in UNMAPPED + STORAGE)
    return stamp, (sum(mw[key] * factor for key, factor in FACTORS.items()) / covered
                   if covered else None), covered / total if total else 0


def fetch_kpx():
    req = Request(KPX_URL, headers={"Accept": "text/html", "Cache-Control": "no-cache"})
    try:
        with build_opener(_NoRedirect()).open(req, timeout=12) as response:
            if response.status != 200:
                raise SignalError("http_unavailable")
            body = response.read(MAX_BODY + 1)
    except (URLError, TimeoutError, HTTPException, OSError) as exc:
        raise SignalError("http_unavailable") from exc
    if len(body) > MAX_BODY:
        raise SignalError("response_too_large")
    try:
        return parse_kpx(body.decode("utf-8"))
    except SignalError:
        raise
    except (UnicodeError, ValueError, TypeError, KeyError, AttributeError, OverflowError) as exc:
        raise SignalError("invalid_chart") from exc


class KpxMixSource:
    def __init__(self, *, fetch=fetch_kpx, tick=monotonic, refresh_seconds=60):
        self.fetch, self.tick, self.refresh_seconds = fetch, tick, refresh_seconds
        self.last_tick = self.fetched_at = self.observation = None
        self.status = "not_requested"

    def decide(self, *, when=None, alpha=.15, fallback=.90):
        if not 0 <= fallback <= 1 or not (math.isfinite(alpha) and alpha >= 0):
            raise ValueError("invalid fallback or alpha")
        if when is not None and when.utcoffset() is None:
            raise ValueError("decision clock must be timezone aware")
        tick = self.tick()
        if self.last_tick is None or tick - self.last_tick >= self.refresh_seconds:
            self.last_tick = tick
            try:
                self.observation = self.fetch()
                self.status = "generation_mix_estimate"
            except SignalError as exc:
                self.observation, self.status = None, str(exc)
            self.fetched_at = datetime.now(timezone.utc) if when is None else when
        when = datetime.now(timezone.utc) if when is None else when
        status = self.status
        stamp, intensity, coverage = self.observation or (None, None, None)
        if stamp is not None:
            age = when - stamp
            if age < timedelta():
                status = "future_observation"
            elif age > MAX_AGE:
                status = "stale_observation"
            elif coverage < MIN_COVERAGE or intensity is None:
                status = "insufficient_coverage"
        use_proxy = status == "generation_mix_estimate"
        threshold = adaptive_threshold(intensity, alpha) if use_proxy else fallback
        return threshold, {
            "source": "kpx_public_generation_chart", "grid": "KR", "status": status,
            "fetched_at": self.fetched_at.isoformat(),
            "observed_at": stamp.isoformat() if stamp else None,
            "method": "ipcc_ar5_lifecycle_mapped_market_mix_v1",
            "mapped_share_of_reported_market_output": coverage,
            "estimated_gco2e_per_kwh": intensity if use_proxy else None,
            "policy": "adaptive_proxy" if use_proxy else "fixed_fallback",
            "threshold": threshold,
        }


if __name__ == "__main__":
    print(json.dumps(KpxMixSource().decide()[1], allow_nan=False))
