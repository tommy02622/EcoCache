"""Replay EcoCache policies using synthetic, versioned retrieval candidates."""
import argparse
import json
from pathlib import Path

from cache_policy import adaptive_threshold, route_retrieval


def replay(fixture, *, alpha=0.15):
    cases = fixture["cases"]
    ids = [case["id"] for case in cases]
    if fixture["fixture_version"] != 1 or not ids or len(set(ids)) != len(ids):
        raise ValueError("expected nonempty fixture v1 with unique case IDs")
    report = {}
    for mode in ("no_cache", "fixed", "adaptive"):
        results = []
        for case in cases:
            threshold = (adaptive_threshold(case["ci"], alpha) if mode == "adaptive"
                         else 0.90 if mode == "fixed" else None)
            outcome = route_retrieval(
                lambda: ([{"score": case["qa_score"], "doc": case["qa_doc"]}]
                         if case["qa_doc"] is not None else [], {}),
                lambda: ([{"doc": case["docs_doc"]}]
                         if case["docs_doc"] is not None else [], {}),
                threshold=threshold, cache_enabled=mode != "no_cache",
            )
            got = next((row["doc"] for row in outcome["results"]), None)
            results.append({"id": case["id"], "threshold": threshold,
                            "source": outcome["source"],
                            "correct": got == case["expected_doc"],
                            "qa_lookup": "qa_retrieval" in outcome["metrics"],
                            "doc_lookup": "documents_retrieval" in outcome["metrics"]})
        report[mode] = {
            "cases": len(results), "correct": sum(r["correct"] for r in results),
            "cache_hits": sum(r["source"] == "qa_pairs" for r in results),
            "false_cache_hit_ids": [r["id"] for r in results
                                    if r["source"] == "qa_pairs" and not r["correct"]],
            "qa_lookups": sum(r["qa_lookup"] for r in results),
            "doc_lookups": sum(r["doc_lookup"] for r in results),
        }
    return {"fixture_version": 1, "synthetic": True, "alpha": alpha, "policies": report}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, default=Path(__file__).with_name("fixtures") / "cache-policy-v1.json")
    parser.add_argument("--alpha", type=float, default=0.15)
    args = parser.parse_args()
    print(json.dumps(replay(json.loads(args.fixture.read_text(encoding="utf-8")), alpha=args.alpha), indent=2))
