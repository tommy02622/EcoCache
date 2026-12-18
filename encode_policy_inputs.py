"""Build local, reproducible semantic retrieval features. No key, server or LLM."""
import argparse
import hashlib
import json
from pathlib import Path

REVISION = '7074d66aa46562342193ca4feb3d89bf9dad71b4'
MODEL = 'dragonkue/BGE-m3-ko'
ROOT = Path(__file__).resolve().parent


def load():
    from config import DOC_PATHS, QA_PATHS
    def rows(paths):
        return [row for path in paths for row in json.loads(path.read_bytes())]
    docs = {d['doc_id']: d for d in rows(DOC_PATHS)}
    qa = rows(QA_PATHS)
    queries = rows([ROOT / 'test_queries.json'])
    if len(set(q['source_doc_id'] for q in qa)) != len(qa):
        raise ValueError('expected one QA per source')
    keys = [q['source_doc_id'] for q in qa]
    if set(keys) != set(docs):
        raise ValueError('QA and document index do not match')
    # No benchmark labels in encoder inputs. Titles are a compact second index.
    texts = [q['query'] for q in queries]
    texts += [docs[k]['meta']['title'] for k in keys]
    texts += ['Q: '+q['question']['text']+'\nA: '+q['answer']['text'] for q in qa]
    return queries, keys, texts


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('output', type=Path)
    ap.add_argument('--download', action='store_true', help='Allow pinned model download')
    args = ap.parse_args()
    import torch
    from sentence_transformers import SentenceTransformer
    torch.set_num_threads(4)
    queries, keys, texts = load()
    model = SentenceTransformer(MODEL, revision=REVISION, device='cpu',
                                local_files_only=not args.download, trust_remote_code=False)
    model.max_seq_length = 192
    vec = model.encode(texts, batch_size=8, normalize_embeddings=True, show_progress_bar=False)
    n, k = len(queries), len(keys)
    titles = vec[:n] @ vec[n:n+k].T
    cached = vec[:n] @ vec[n+k:].T
    out = []
    for case, ds, cs in zip(queries, titles, cached):
        def best(scores):
            return [[keys[i], round(float(scores[i]), 6)] for i in (-scores).argsort(kind='stable')[:5]]
        out.append(dict(id=case['id'], qa=best(cs), docs=best(ds)))
    digest = hashlib.sha256(json.dumps([texts, keys], ensure_ascii=False).encode()).hexdigest()
    data = dict(model=MODEL, revision=REVISION, max_length=192, documents=k, inputs_sha256=digest,
                queries_sha256=hashlib.sha256((ROOT/'test_queries.json').read_bytes().replace(b'\r\n', b'\n')).hexdigest(),
                rows=out)
    args.output.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False)+'\n', encoding='utf8')


if __name__ == '__main__':
    main()
