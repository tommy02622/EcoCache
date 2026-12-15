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

Never substitute GB intensity for Korean data. The opt-in Korean path below
uses a generation-mix estimate, not a Korean carbon-intensity API.

## Korean generation-mix estimate (opt-in)

```sh
python -m kpx_signal
python -m unittest test_kpx_signal test_carbon_signal test_cache_policy
python run_eval.py --mode ciasc --carbon-source kr-kpx-mix --test-file test_queries.json
```

The first command needs no API key or installed search services. It reads the
public KPX chart over HTTPS; this is an HTML data interface, not a supported
carbon-intensity API. The chart contains observed market output by fuel in MW.
The default legacy policy and separate GB option remain unchanged.

The experimental input is the generation-weighted average of **mapped market
sources only**, in estimated gCO₂e/kWh, using technology median lifecycle factors
from [IPCC AR5 WGIII Annex III, Table A.III.2](https://www.ipcc.ch/site/assets/uploads/2018/02/ipcc_wg3_ar5_annex-iii.pdf).
Mappings: coal and domestic coal 820 (pulverized coal proxy for both), gas 490
(combined-cycle proxy), nuclear 12, conventional hydro 24, wind 11 (onshore
proxy), market solar 48 (utility PV proxy). Technology mixes within fuel
groups are not known. Oil, mixed categories, and positive battery/pumped
storage output are not assigned zero emissions: they count against the mapped
share. Negative storage values are consumption, not generation. KPX solar
PPA/BTM estimates and imports, losses, and storage charging history are not
included. The mapped share is computed over the reported market categories,
**not** over total Korean generation or electricity consumption.

A timestamp older than 20 minutes, a future value, a failed fetch, a changed
schema or under 90% mapped output returns the fixed 0.90 threshold rather
than a made-up number. The 90% threshold is a guard, not a statistical error
bound. The imported cache-policy formula is not re-calibrated for lifecycle
units. This is not measured or official KEPCO/KPX carbon intensity and is
unsuitable for carbon accounting, emission-saving claims, or production use.

Two KR chart observations, replayed through the actual evaluation routing code
with the same stub QA similarity of 0.7100, produced:

| KPX time (KST) | Covered market output | Estimated gCO₂e/kWh | Threshold | Route |
|---|---:|---:|---:|---|
| 2026-12-15 21:50 | 92.83% | 462.56 | 0.7124 | Documents |
| 2026-12-16 08:00 | 94.28% | 467.04 | 0.7080 | QA cache |
| Same 08:00 observation replayed at 08:21 | 94.28% | not used | 0.9000 | Documents |

The 08:00 record was also fetched live from the command and when running the
real evaluation control path. The archived 21:50 response was replayed offline.
The query scores were stubs, not measurements from Qdrant or a language model;
this verifies routing, not answer quality.
