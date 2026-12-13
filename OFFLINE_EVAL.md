# EcoCache offline evaluation audit

No API keys, model downloads, or Qdrant required:

```sh
python -m unittest -v test_audit_eval
python run_eval.py --summary-only --log-file b1_eval_log.jsonl
python audit_eval.py --labels test_queries.json --log b1_eval_log.jsonl
```

The last command is expected to exit 2: this archived run contains 50 queries
and none match the 80 labels in `test_queries.json`. This is missing
coverage, not 0% accuracy. The archived similarity is not accuracy.

To audit a live run, use a **fresh** log path (the runner appends) and the
same label file for both commands. This step requires the existing model and
Qdrant setup:

```sh
python run_eval.py --mode b2 --test-file test_queries.json --log-file fresh-b2.jsonl
python audit_eval.py --labels test_queries.json --log fresh-b2.jsonl --k 3
```

Routing accuracy excludes `either` labels. Document Hit@k and MRR@k score
the first matching acceptable document based on logged retrieval order, not
the answer text or similarity. Cache hits require a `source_doc_id`; old
logs may lack it and cannot verify that metric. Partial coverage, missing
required provenance, invalid data, and duplicate entries exit 2. Retrieval
misses in otherwise auditable runs are listed in the report.
