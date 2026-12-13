"""Threshold and routing rules shared by live and replay runs."""
import math


def adaptive_threshold(ci, alpha=0.15, *, base=0.75, minimum=0.70, maximum=0.95):
    if not all(math.isfinite(v) for v in (ci, alpha, base, minimum, maximum)):
        raise ValueError("threshold inputs must be finite")
    if ci < 0 or alpha < 0 or not 0 <= minimum <= base <= maximum <= 1:
        raise ValueError("invalid carbon intensity, alpha, or threshold bounds")
    normalized = min(1.0, max(0.0, (ci - 350) / 150))
    return round(min(maximum, max(minimum, base - alpha * (normalized - 0.5))), 4)


def route_retrieval(fetch_qa, fetch_documents, *, threshold, cache_enabled=True):
    """Run the same retrieval stages in live and replay environments."""
    metrics = {}
    qa_score = None
    if cache_enabled:
        if not math.isfinite(threshold) or not 0 <= threshold <= 1:
            raise ValueError("cache threshold must be finite and within [0, 1]")
        qa_results, metrics["qa_retrieval"] = fetch_qa()
        if qa_results:
            qa_score = qa_results[0]["score"]
            if math.isfinite(qa_score) and qa_score >= threshold:
                return {"source": "qa_pairs", "results": qa_results,
                        "qa_top1_score": qa_score, "metrics": metrics}
    docs, metrics["documents_retrieval"] = fetch_documents()
    return {"source": "documents", "results": docs,
            "qa_top1_score": qa_score, "metrics": metrics}
