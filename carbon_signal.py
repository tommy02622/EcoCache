"""Optional Great Britain NESO observations for cache routing (not emissions accounting)."""
import json
import math
from dataclasses import dataclass
from http.client import HTTPException
from datetime import datetime, timedelta, timezone
from time import monotonic
from urllib.error import URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from cache_policy import adaptive_threshold

NESO_URL = "https://api.carbonintensity.org.uk/intensity"
MAX_BODY = 64 * 1024
FRESHNESS = timedelta(minutes=45)


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


@dataclass(frozen=True)
class Observation:
    actual: float
    interval_start: datetime
    interval_end: datetime


class SignalError(ValueError):
    pass


def _timestamp(value):
    if not isinstance(value, str):
        raise SignalError("invalid_timestamp")
    try:
        dt = datetime.fromisoformat(value)
    except ValueError as exc:
        raise SignalError("invalid_timestamp") from exc
    if dt.tzinfo is None:
        raise SignalError("invalid_timestamp")
    return dt.astimezone(timezone.utc)


def parse_neso(payload):
    """Parse the single 30-minute observation returned by /intensity."""
    try:
        rows = payload["data"]
        if not isinstance(rows, list) or len(rows) != 1:
            raise SignalError("unexpected_rows")
        row = rows[0]
        start, end = _timestamp(row["from"]), _timestamp(row["to"])
        actual = row["intensity"]["actual"]
    except (TypeError, KeyError) as exc:
        raise SignalError("invalid_payload") from exc
    if end - start != timedelta(minutes=30):
        raise SignalError("invalid_interval")
    if actual is None:
        raise SignalError("no_actual")
    if type(actual) not in (int, float) or not 0 <= actual <= 3000 or not math.isfinite(actual):
        raise SignalError("invalid_actual")
    return Observation(float(actual), start, end)


def fetch_neso():
    request = Request(NESO_URL, headers={"Accept": "application/json"})
    try:
        with build_opener(_NoRedirect()).open(request, timeout=12) as response:
            if response.status != 200:
                raise SignalError("http_unavailable")
            body = response.read(MAX_BODY + 1)
    except (URLError, TimeoutError, HTTPException, OSError) as exc:
        raise SignalError("http_unavailable") from exc
    if len(body) > MAX_BODY:
        raise SignalError("response_too_large")
    try:
        data = json.loads(body)
    except (ValueError, UnicodeError) as exc:
        raise SignalError("invalid_json") from exc
    return parse_neso(data)


class NesoSource:
    """Refresh no more than once per minute by default; recheck age per decision."""
    def __init__(self, *, fetch=fetch_neso, tick=monotonic, refresh_seconds=60):
        self.fetch, self.tick, self.refresh_seconds = fetch, tick, refresh_seconds
        self.last_tick = self.fetched_at = self.observation = None
        self.error = "not_requested"

    def decide(self, *, when=None, alpha=.15, fallback=.90):
        if not 0 <= fallback <= 1 or not (math.isfinite(alpha) and alpha >= 0):
            raise ValueError("invalid fallback or alpha")
        if when is not None and when.tzinfo is None:
            raise ValueError("decision clock must be timezone aware")
        tick = self.tick()
        if self.last_tick is None or tick - self.last_tick >= self.refresh_seconds:
            self.last_tick = tick
            try:
                self.observation = self.fetch()
                self.error = None
            except SignalError as exc:
                self.observation, self.error = None, str(exc)
            self.fetched_at = datetime.now(timezone.utc) if when is None else when
        when = datetime.now(timezone.utc) if when is None else when
        obs = self.observation
        status = self.error
        if obs is not None:
            age = when - obs.interval_end
            if age < timedelta():
                status = "future_actual"
            elif age > FRESHNESS:
                status = "stale_actual"
            else:
                status = "actual"
        use_actual = status == "actual"
        threshold = adaptive_threshold(obs.actual, alpha) if use_actual else fallback
        provenance = {"source": "neso", "grid": "GB", "status": status,
                      "fetched_at": self.fetched_at.isoformat(),
                      "interval_start": obs.interval_start.isoformat() if obs else None,
                      "interval_end": obs.interval_end.isoformat() if obs else None,
                      "intensity_gco2_per_kwh": obs.actual if use_actual else None,
                      "policy": "adaptive" if use_actual else "fixed_fallback",
                      "threshold": threshold}
        return threshold, provenance


if __name__ == "__main__":
    _, result = NesoSource().decide()
    print(json.dumps(result, allow_nan=False))
