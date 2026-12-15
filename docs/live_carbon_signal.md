# Optional live carbon signal for EcoCache

The default CIASC evaluation still reads the static Korean time-of-day table,
now marked `static_proxy` in evaluation logs. It does **not** read a live Korean
carbon-intensity API. The separate option below consumes the [official NESO
Carbon Intensity API](https://api.carbonintensity.org.uk/) for **Great Britain**;
do not use it as a Korean grid signal.

```sh
python -m carbon_signal
python -m unittest test_carbon_signal test_cache_policy
# This evaluation command uses your normally configured search services:
python run_eval.py --mode ciasc --carbon-source gb-neso --test-file test_queries.json
```

The no-credentials probe reads `https://api.carbonintensity.org.uk/intensity`.
The adapter uses the provider's `actual` field, not the forecast, only for a
completed 30-minute interval that ended at most 45 minutes ago. If the response
is stale, future-dated, malformed, too large, forecast-only, or unreachable,
the evaluation uses the existing B2 policy's fixed threshold (0.90).
Within an evaluation run, the signal is fetched at most once per minute and
checked for freshness on every question. The default GB log filename is
separate from the legacy proxy run. `carbon_policy` records source, grid,
provider interval, local fetch time, validation status, policy and threshold.
The input signal affects only the cache decision, not the energy meter
or carbon accounting.

## What the tests prove

The deterministic route test calls the real `run_eval → query.rag_search →
route_retrieval` path with stub search results; it makes no Qdrant or model
request. Given the same QA similarity 0.74 and alpha 0.15:

| Signal in test | Threshold | Route |
|---|---:|---|
| 375 gCO₂/kWh | 0.8000 | Document retrieval after QA lookup |
| 465 gCO₂/kWh | 0.7100 | QA cache hit; document lookup skipped |
| Unavailable | 0.9000 | Fixed fallback, document retrieval |

These two intensity levels are **fixtures**, not British API observations.
An actual under 350 gCO₂/kWh yields 0.8250 at alpha 0.15 because the existing
formula clips below that intensity. Different actual values on that side of
the scale can result in identical thresholds. Offline route tests show the
wiring and fallback, not any quality, latency, or emissions improvement.

Korean [KPX data](https://new.kpx.or.kr/powerSource.es?device=chart&mid=a10606030000)
provides generation in MW, not a carbon-intensity figure. A KR adapter would
need either an authorized region-specific intensity feed, or a separately
audited production-mix estimate with explicit factors, storage/unknown
handling, uncertainty and timestamp validation. Never silently substitute
GB intensity for Korean data.
