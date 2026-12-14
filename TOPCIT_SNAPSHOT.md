# EcoCache: offline TOPCIT snapshot demo

Run from the repository root with Python 3.10+ (no downloads or keys):

```bash
python -m unittest -v test_topcit_snapshot
python topcit_snapshot.py
python topcit_snapshot.py --mode adaptive --query "제26회 TOPCIT 단체 접수 마감이 언제인가요?"
```

This is an additive CLI. It does not change the live demo, model inference,
or previous audit / synthetic-policy results. It reads the repository's public
notice corpus `sw_upstage_output/inha_notice_data.json` (Git blob
`d21a237d11bbfe3945c5d47974560fed9bf7480f`), ranks notices lexically using
BM25, and extracts exact round/field dates from dated notice labels or the
annual table. A dedicated non-provisional notice takes priority over the
annual schedule. OCR fragments and unrelated administrative dates are not
used. Answers include the document ID, URL, ISO date and provisional flag.

The evidence supports these examples in this frozen snapshot, not current deadlines:

- Round 25 group deadline: 2026-04-08, `inha_notice_002`.
- Round 26 group deadline: 2026-09-04, **provisional**, `inha_notice_014`.
- Round 25 exam date: 2026-05-16, `inha_notice_002`.
- Round 27 is unsupported: abstains (`answer: null`).

## Reproducible comparison

Three seed questions are used to populate the cache. Versioned regression v1
contains 14 differently worded questions, including paraphrases, confusable
fields and unsupported requests. No exact seed string is in the test set.
One regression phrasing guided a parser correction, so this is a development
regression set, not an independently sampled benchmark.

| Policy | Exact fact or correct abstention | Cache hits | False reuse | QA stages | Document stages | Local median, one run |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| No cache | 14/14 | 0 | 0 | 0 | 14 | 0.1383 ms |
| Fixed (0.90) | 14/14 | 0 | 0 | 14 | 14 | 0.1584 ms |
| Adaptive α=0.15 | 14/14 | 2 | 0 | 14 | 12 | 0.1367 ms |

Round and field must match before a cache answer can be reused. Fixture carbon
intensity values are inputs to the threshold rule, not measured grid values.
Counts are invocations, including invocations that return no answer.
The isolated process timed query execution only with a prebuilt index/cache;
differences at this scale do not establish a latency advantage. This does not
measure model accuracy, production latency, energy or emissions. The parser
supports the two TOPCIT date fields only, not general notice Q&A.

## Source precedence and conflicting evidence

The offline parser tracks each date's origin separately from its provisional flag.
A dedicated round notice beats the annual schedule regardless of BM25 score.
If sources at the highest available rank disagree on the date, the system
abstains instead of picking or caching the closest phrasing. Duplicate notices
with the same date still return a cited answer. Explicit supersession chains and
live external updates are not implemented.

Three synthetic regression cases cover a lexically stronger annual table,
conflicting dedicated notices in both document orders, and agreeing duplicates.
Before this change, the first case could return the annual date and the
conflicting case could cache one arbitrary date. These regression fixtures are
not new public notice dates. The frozen 14-case development results above still
match; only the offline demo is changed.
