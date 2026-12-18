"""Compare Korean KPX cache policies without using a private key or a hosted LLM."""
import argparse
import hashlib
import json
import math
from pathlib import Path

from cache_policy import route_retrieval
from kpx_signal import KpxMixSource
from topcit_snapshot import CASE_FILE, SNAPSHOT, Retriever

ROOT = Path(__file__).resolve().parent
DEFAULT = ROOT / "fixtures/bge-policy.json"
EVIDENCE_FIELDS = ("round", "field", "date", "provisional", "citation")


def check_inputs(records, raw):
    cases = json.loads(raw)
    if hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest() != records["queries_sha256"]:
        raise ValueError("benchmark changed: rebuild embeddings")
    ids = [case["id"] for case in cases]
    if not ids or len(set(ids)) != len(ids) or ids != [r["id"] for r in records["rows"]]:
        raise ValueError("benchmark and rankings do not align")
    for row in records["rows"]:
        for key in ("qa", "docs"):
            results = row[key]
            if len(results) != 5 or len({k for k, _ in results}) != 5:
                raise ValueError("expected five unique sources")
            if any(not isinstance(k, str) or not k or type(score) not in (float, int)
                   or not -1 <= score <= 1 for k, score in results):
                raise ValueError("invalid rank or similarity")
            if results != sorted(results, key=lambda r: -r[1]):
                raise ValueError("unordered retrieval")
    return cases


def route(row, mode, threshold, urls):
    # Rank agreement needs a title-index probe even on a cache hit.
    candidate, sim = row["qa"][0]
    agreement = urls[candidate] == urls[row["docs"][0][0]]
    allow = mode != "no_cache" and (mode != "agree" or agreement)
    return route_retrieval(
        lambda: ([dict(id=candidate, score=sim)], {}),
        lambda: ([dict(id=k, score=s) for k, s in row["docs"]], {}),
        threshold=threshold, cache_enabled=allow)


def benchmark(records, raw, theta):
    cases = check_inputs(records, raw)
    from encode_policy_inputs import load
    from config import DOC_PATHS
    _, keys, texts = load()
    if hashlib.sha256(json.dumps([texts, keys], ensure_ascii=False).encode()).hexdigest() != records["inputs_sha256"]:
        raise ValueError("corpus changed: rebuild embeddings")
    urls = {r["doc_id"]: r["source"]["url"] for p in DOC_PATHS for r in json.loads(p.read_bytes())}
    if not all(urls.values()):
        raise ValueError("missing source URL")
    fixture = json.loads(CASE_FILE.read_bytes())
    corpus = SNAPSHOT.read_bytes()
    if hashlib.sha1(f"blob {len(corpus)}\0".encode()+corpus).hexdigest() != "d21a237d11bbfe3945c5d47974560fed9bf7480f":
        raise ValueError("unexpected TOPCIT corpus")
    faq = Retriever(json.loads(corpus), fixture["cache_seeds"])
    reports = {}
    for mode, threshold in [("no_cache", .90), ("fixed", .90), ("kpx", theta), ("agree", theta)]:
        hits, bad, misses, unknown_hits = [], [], [], []
        scoped = url_matches = 0
        for row, case in zip(records["rows"], cases):
            result = route(row, mode, threshold, urls)
            cache = result["source"] == "qa_pairs"
            if cache:
                hits.append(case["id"])
            expected = case["expected_doc_ids"]
            if not expected:
                if cache:
                    unknown_hits.append(case["id"])
                continue
            scoped += 1
            top = result["results"][0]["id"]
            url_ok = urls[top] in {urls[k] for k in expected}
            url_matches += url_ok
            if top not in expected:
                misses.append(case["id"])
                if cache and not url_ok:
                    bad.append(case["id"])
        reports[mode] = dict(threshold=None if mode == "no_cache" else threshold,
                             queries=len(cases), cache_hits=len(hits), cache_hit_ids=hits,
                             cache_wrong_source_ids=bad, out_of_scope_cache_hits=unknown_hits,
                             out_of_scope=len(cases)-scoped, labeled_sources=scoped,
                             unique_urls=len(set(urls.values())), top1_url_matches=url_matches,
                             top1_source_matches=scoped-len(misses), top1_miss_ids=misses)
        if mode == "agree":
            continue
        answers = []
        for case in fixture["unseen"]:
            row = faq.search(case["query"], mode=mode, threshold=threshold)
            fact = row["answer"]
            actual = {k: fact[k] for k in EVIDENCE_FIELDS} if fact else None
            answers.append(dict(id=case["id"], route=row["source"], correct=actual == case["expected"],
                                answer=actual, url=fact["url"] if fact else None))
        reports[mode]["topcit"] = dict(
            exact=sum(r["correct"] for r in answers),
            correct_abstentions=sum(r["correct"] and not r["answer"] for r in answers),
            document_lookups=sum(r["route"] == "documents" for r in answers),
            cases=answers)
    return reports


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--rankings", type=Path, default=DEFAULT)
    ap.add_argument("--threshold", type=float, help="offline replay, no HTTP requests")
    ap.add_argument("--output", type=Path)
    ap.add_argument("--ask", help="answer one supported TOPCIT question using the Korean policy")
    args = ap.parse_args()
    if args.threshold is None:
        theta, info = KpxMixSource().decide()
    else:
        if not math.isfinite(args.threshold) or not 0 <= args.threshold <= 1:
            ap.error("threshold must be between 0 and 1")
        theta, info = args.threshold, {"status": "offline", "threshold": args.threshold}
    if args.ask:
        fixture = json.loads(CASE_FILE.read_bytes())
        engine = Retriever(json.loads(SNAPSHOT.read_bytes()), fixture["cache_seeds"])
        row = engine.search(args.ask, mode="kpx", threshold=theta)
        print(json.dumps(dict(signal=info, **row), indent=2, ensure_ascii=False, allow_nan=False))
        return
    ranking = json.loads(args.rankings.read_bytes())
    report = dict(signal=info, inputs=ranking["inputs_sha256"],
                  results=benchmark(ranking, (ROOT/"test_queries.json").read_bytes(), theta))
    if args.output:
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)+"\n",
                               encoding="utf8")
    print(info["status"], theta)
    print("mode        URL top1     hits    wrong cache    TOPCIT exact    doc reads")
    for mode, r in report["results"].items():
        faq = r.get("topcit", {})
        print(f"{mode:11} {r['top1_url_matches']:2}/{r['labeled_sources']}        "
              f"{r['cache_hits']:2}      {len(r['cache_wrong_source_ids']):2}             "
              f"{faq.get('exact','-')}              {faq.get('document_lookups','-')}")


if __name__ == "__main__":
    main()
