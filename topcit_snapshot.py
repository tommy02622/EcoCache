"""Frozen TOPCIT FAQ: offline lexical retrieval and evidence-grounded dates."""
import argparse
from dataclasses import asdict, dataclass
from datetime import date
import hashlib
import json
import math
from pathlib import Path
import re
import statistics
from collections import Counter
from time import perf_counter_ns

from cache_policy import adaptive_threshold, route_retrieval

ROOT = Path(__file__).parent
SNAPSHOT = ROOT / "sw_upstage_output" / "inha_notice_data.json"
CASE_FILE = ROOT / "fixtures" / "topcit-snapshot-v1.json"


@dataclass(frozen=True)
class Fact:
    round: int
    field: str
    date: str
    provisional: bool
    citation: str
    url: str
    source_kind: str


FULL_DATE = re.compile(r"(20\d\d)\s*[.년/-]\s*(\d{1,2})\s*[.월/-]\s*(\d{1,2})")
SHORT_DATE = re.compile(r"(\d{1,2})\s*\.\s*(\d{1,2})")


def make_date(parts):
    return date(*map(int, parts)).isoformat()


def extract(doc):
    # Exclude OCR and registration sub-steps; only structured labels are evidence.
    title = doc["meta"]["title"]
    raw = doc["content"]["raw_text"].split("[첨부 이미지")[0]
    citation = doc["doc_id"]
    url = doc["source"]["url"]
    if "TOPCIT" not in title.upper():
        return []
    facts = []
    header = re.search(r"(?:제\s*)?(\d+)\s*회", title)
    if header:
        for field, label in (("group_deadline", "신청기한"), ("exam_date", "평가일정")):
            line = re.search(rf"^\s*{label}\s*:\s*(.*)$", raw, flags=re.M)
            match = FULL_DATE.search(line.group(1)) if line else None
            if match:
                facts.append(Fact(int(header.group(1)), field, make_date(match.groups()), False, citation, url, "round_notice"))
    if "연간" in title and "단체 접수일자" in raw:
        for line in raw.splitlines():
            cols = [col.strip() for col in line.strip().strip("|").split("|")]
            if len(cols) < 3 or not (row := re.fullmatch(r"제?\s*(\d+)\s*회", cols[0])):
                continue
            start, sep, end = cols[1].partition("~")
            start_date = FULL_DATE.search(start)
            long_end = FULL_DATE.search(end)
            short_end = SHORT_DATE.search(end)
            exam = FULL_DATE.search(cols[2])
            if start_date and sep and (long_end or short_end):
                parts = long_end.groups() if long_end else (start_date[1], *short_end.groups())
                facts.append(Fact(int(row[1]), "group_deadline", make_date(parts), True, citation, url, "annual_schedule"))
            if exam:
                facts.append(Fact(int(row[1]), "exam_date", make_date(exam.groups()), False, citation, url, "annual_schedule"))
    return facts


def request(text):
    if not re.search("topcit|탑싯|토픽시트", text.lower()):
        return None
    if re.search(r"개인\s*(?:접수|신청)|보증금", text):
        return None
    rounds = set(re.findall(r"(?:제\s*)?(\d+)\s*(?:회(?:차)?|차)", text))
    group = bool(re.search(r"단체|학교\s*(?:를\s*)?(?:통해|로)|접수|신청|등록", text)
                 and re.search(r"마감|기한|종료|마지막|까지|언제", text))
    exam = bool(re.search(r"(?:시험|평가|응시)\s*(?:날짜|날|일정|당일|일은|일자|일\b|언제|보는|치는|치르)|(?:시험|평가)(?:을|를|는|은)?\s*(?:언제|보|치)", text))
    if len(rounds) != 1 or group == exam:
        return None
    return int(rounds.pop()), "group_deadline" if group else "exam_date"


def tokens(text):
    text = text.lower().replace("탑싯", "topcit").replace("토픽시트", "topcit")
    words = re.findall(r"[a-z]+|[0-9]+|[가-힣]+", text)
    return Counter(words + [w[i:i+2] for w in words if re.fullmatch(r"[가-힣]+", w)
                            for i in range(len(w)-1)])


def cosine(a, b):
    denom = math.sqrt(sum(x*x for x in a.values()) * sum(x*x for x in b.values()))
    return sum(x*b.get(k, 0) for k, x in a.items()) / denom if denom else 0.0


class Retriever:
    def __init__(self, docs, seeds):
        self.index = [(doc, tokens(doc["meta"]["title"] + " " + doc["content"]["raw_text"]), extract(doc))
                      for doc in docs]
        self.df = Counter(term for _, counts, _ in self.index for term in counts)
        self.length = statistics.mean(sum(c.values()) for _, c, _ in self.index)
        self.cache = [(tokens(q), results[0]) for q in seeds if (results := self.retrieve(q))]

    def retrieve(self, query):
        key = request(query)
        if not key:
            return []
        q = tokens(query)
        matches = []
        for doc, counts, facts in self.index:
            n = sum(counts.values())
            score = sum(math.log(1 + (len(self.index) - self.df[t] + 0.5)/(self.df[t] + 0.5))
                        * counts[t] * 2.2 / (counts[t] + 1.2 * (0.25 + 0.75*n/self.length))
                        for t in q if counts[t])
            for fact in facts:
                if (fact.round, fact.field) == key:
                    matches.append((fact.source_kind != "round_notice", -score, fact.citation, fact))
        if not matches:
            return []
        # Authority beats textual similarity. Where sources of the highest
        # authority disagree without an explicit revision relationship, abstain.
        best_rank = min(row[0] for row in matches)
        highest = [row for row in matches if row[0] == best_rank]
        if len({row[-1].date for row in highest}) != 1:
            return []
        return [row[-1] for row in sorted(highest, key=lambda row: row[1:3])]

    def search(self, query, *, mode="no_cache", ci=425, threshold=None):
        if threshold is None:
            threshold = adaptive_threshold(ci) if mode == "adaptive" else 0.90

        def qa():
            key = request(query)
            # Reuse only the same round and same field, before similarity scoring.
            query_tokens = tokens(query)
            rows = [{"score": cosine(query_tokens, seed), "fact": fact}
                    for seed, fact in self.cache if key == (fact.round, fact.field)]
            return sorted(rows, key=lambda row: -row["score"]), {}

        def docs():
            return [{"fact": fact} for fact in self.retrieve(query)], {}

        result = route_retrieval(qa, docs, threshold=threshold, cache_enabled=mode != "no_cache")
        return {"answer": asdict(result["results"][0]["fact"]) if result["results"] else None,
                "source": result["source"], "qa_lookup": "qa_retrieval" in result["metrics"],
                "doc_lookup": "documents_retrieval" in result["metrics"]}


def evaluate(engine, cases):
    report = {}
    for mode in ("no_cache", "fixed", "adaptive"):
        correct = []
        false_reuse = []
        failures = []
        times = []
        qa_lookups = doc_lookups = hits = 0
        for case in cases:
            start = perf_counter_ns()
            row = engine.search(case["query"], mode=mode, ci=case["ci"])
            times.append((perf_counter_ns() - start)/1e6)
            hit = row["source"] == "qa_pairs"
            qa_lookups += row["qa_lookup"]
            doc_lookups += row["doc_lookup"]
            hits += hit
            answer = row["answer"]
            if answer:
                keys = {"round", "field", "date", "provisional", "citation"}
                answer = {key: answer[key] for key in keys}
            passed = answer == case["expected"]
            if not passed:
                failures.append(case["id"])
                if hit:
                    false_reuse.append(case["id"])
            correct.append(passed)
        report[mode] = {"correct": sum(correct), "cases": len(cases), "cache_hits": hits,
                        "false_reuse": false_reuse, "failures": failures, "qa_lookups": qa_lookups,
                        "doc_lookups": doc_lookups, "median_local_ms": round(statistics.median(times), 4)}
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--query")
    parser.add_argument("--mode", choices=["no_cache", "fixed", "adaptive"], default="no_cache")
    parser.add_argument("--snapshot", type=Path, default=SNAPSHOT)
    options = parser.parse_args()
    fixture = json.loads(CASE_FILE.read_text(encoding="utf-8"))
    seed_keys = {re.sub(r"[^a-z0-9가-힣]", "", q.lower()) for q in fixture["cache_seeds"]}
    if any(re.sub(r"[^a-z0-9가-힣]", "", c["query"].lower()) in seed_keys for c in fixture["unseen"]):
        parser.error("unseen split contains an exact cache seed")
    snapshot_file = options.snapshot.read_bytes()
    blob = hashlib.sha1(f"blob {len(snapshot_file)}\0".encode() + snapshot_file).hexdigest()
    if options.snapshot == SNAPSHOT and blob != "d21a237d11bbfe3945c5d47974560fed9bf7480f":
        parser.error("default corpus does not match the frozen git blob")
    engine = Retriever(json.loads(snapshot_file), fixture["cache_seeds"])
    result = (engine.search(options.query, mode=options.mode) if options.query else
              {"scope": "local frozen snapshot; no energy or model measurements",
               "snapshot_git_blob": blob, "results": evaluate(engine, fixture["unseen"])})
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
