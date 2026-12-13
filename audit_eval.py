"""Audit labeled EcoCache retrieval logs offline, without model or database access."""
import argparse
import json
from pathlib import Path


def _unique_index(rows, key, name):
    result = {}
    for index, row in enumerate(rows, 1):
        value = row.get(key) if isinstance(row, dict) else None
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{name} item {index}: missing {key}")
        if value in result:
            raise ValueError(f"{name} item {index}: duplicate {key}; export one run")
        result[value] = row
    return result


def _fraction(hits, total):
    return {"hits": hits, "total": total, "rate": hits / total if total else None}


def audit(tests, entries, k=3):
    if not isinstance(tests, list) or not tests:
        raise ValueError("labels must be a nonempty JSON array")
    if k < 1:
        raise ValueError("k must be positive")
    labels = _unique_index(tests, "query", "labels")
    log = _unique_index(entries, "query", "log")
    routes = []
    ranks = []
    unscorable = []
    misses = []
    missing = []
    for query, label in labels.items():
        case = label.get("id", query)
        source = label.get("expected_source", "either")
        expected_ids = label.get("expected_doc_ids", [])
        if source not in ("qa_pairs", "documents", "either"):
            raise ValueError(f"{case}: invalid expected_source")
        if not isinstance(expected_ids, list) or any(
            not isinstance(i, str) or not i.strip() for i in expected_ids
        ):
            raise ValueError(f"{case}: expected_doc_ids must be a list of nonblank strings")
        if query not in log:
            missing.append(case)
            continue
        entry = log[query]
        actual = entry.get("source")
        results = entry.get("results")
        if actual not in ("qa_pairs", "documents") or not isinstance(results, list) or any(
            not isinstance(hit, dict) for hit in results
        ):
            raise ValueError(f"{case}: invalid log source or results")
        if source != "either":
            routes.append(actual == source)
            if actual != source:
                misses.append({"id": case, "reason": "wrong_source", "actual": actual})
        if expected_ids:
            # Row order is the presented retrieval order. A qa_id is not a document ID.
            field = "source_doc_id" if actual == "qa_pairs" else "doc_id"
            identifiers = [hit.get(field) for hit in results[:k]]
            if identifiers and not all(identifiers):
                unscorable.append(case)
                continue
            rank = next((i for i, value in enumerate(identifiers, 1) if value in expected_ids), None)
            ranks.append(rank)
            if rank is None:
                misses.append({"id": case, "reason": "document_not_in_top_k"})
    matched = len(labels) - len(missing)
    return {
        "coverage": _fraction(matched, len(labels)),
        "extra_log_queries": len(log.keys() - labels.keys()),
        "route_accuracy": _fraction(sum(routes), len(routes)),
        "document_hit_at_k": {"k": k, **_fraction(sum(r is not None for r in ranks), len(ranks))},
        "mrr_at_k": sum(1 / rank for rank in ranks if rank) / len(ranks) if ranks else None,
        "missing_label_ids": missing,
        "unscorable_document_ids": unscorable,
        "failures": misses,
    }


def read_log(path):
    rows = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if line.strip():
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{number}: {exc.msg}") from exc
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--labels", type=Path, required=True)
    parser.add_argument("--log", type=Path, required=True)
    parser.add_argument("--k", type=int, default=3)
    args = parser.parse_args(argv)
    try:
        report = audit(json.loads(args.labels.read_text(encoding="utf-8")), read_log(args.log), args.k)
    except (OSError, ValueError) as exc:
        parser.exit(2, f"error: {exc}\n")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    # Partial or unauditable runs must never be mistaken for a full benchmark.
    return 2 if report["missing_label_ids"] or report["unscorable_document_ids"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
