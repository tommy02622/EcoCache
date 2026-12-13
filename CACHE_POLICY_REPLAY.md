# Reproduce EcoCache's cache-routing trade-off offline

```sh
python -m unittest -v test_cache_policy test_audit_eval
python replay_cache_policy.py
python replay_cache_policy.py --alpha 0.50
```

No model, Qdrant, network, or credentials are needed. The live retrieval
wrapper and this replay use the same policy functions. The replay substitutes
hand-authored retrieval candidates for the model's results. It does not
measure latency, power, emissions or production model accuracy.

Default α=0.15 on the versioned 12-case synthetic fixture:

| Mode | Correct selections | Cache hits | False cache hits | QA lookups | Document lookups |
| --- | ---: | ---: | ---: | ---: | ---: |
| No cache | 10/12 | 0 | 0 | 0 | 12 |
| Fixed, θ=0.90 | 10/12 | 4 | 1 | 12 | 8 |
| Adaptive | 8/12 | 8 | 3 | 12 | 4 |

“Correct” means that the selected top candidate matches the expected document,
or that the fixture has no expected document and the selected path returns no
result. These created cases deliberately include similar-looking incorrect
cache candidates (entity and year swaps), so the table exposes the risk of
counting cache hits alone. Lookups are counts, not cost estimates.

The live B1 evaluator now skips QA retrieval entirely. Adaptive evaluation
takes the caller's α, samples carbon intensity once per query, and computes
the threshold from a fixed base of 0.75 without writing global configuration.
The current intensity provider still uses the project's hourly proxy, not
live grid readings. New live logs record whether cache was enabled and the
per-query threshold; historic B1/CIASC runs are not directly comparable.
