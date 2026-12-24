#!/usr/bin/env python3
"""Would embeddings make agentic-code search better? Score keyword, vector and fused ranking on the search suite.

Needs a local embedding server with an OpenAI-compatible /v1/embeddings route, for example llama.cpp:

    llama-server -m Qwen3-Embedding-0.6B-Q8_0.gguf --embedding --pooling last --port 8090
    python3 benchmarks/search/embed_eval.py --url http://127.0.0.1:8090/v1 --model qwen3-embedding [--repeat 2]

Corpus and cases are the search suite's (bin/ and scripts/ at its pinned commit, cases.json, traps.json). Each definition is embedded
as "path name" plus its first 60 lines; a query is sent with --query-prefix (default: the instruction format used
with Qwen3-Embedding, an instruction line then "Query:"; pass "" for models without one). Fusion follows qmd:
reciprocal rank fusion, score = sum of 1/(60 + rank + 1) over the keyword and vector lists, plus 0.05 for a first
place and 0.02 for second or third in either list. Prints hit@rank per route and case group, and exits 0. It changes
nothing and decides nothing: embeddings go into agentic-code search only if `hybrid` beats `keyword` by more than the
spread between repeats, on two runs, and loses no case that keyword passes. Loopback servers only, unless
LOCAL_LLM_ALLOW_REMOTE=1.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / 'bin'))
sys.path.insert(0, str(HERE))
import agentic_code  # noqa: E402
import llm_client  # noqa: E402
import run as suite  # noqa: E402

QUERY_PREFIX = ('Instruct: Given a description of what some code does, retrieve the function that does it\n'
                'Query:')
RRF_K = 60
CHUNK_LINES = 60


def chunk_texts(index):
    """[(id, text)] in a stable order: one per definition, "path name" then its first CHUNK_LINES lines."""
    out = []
    for path in sorted(index):
        lines = (suite.CORPUS_ROOT / path).read_text(encoding='utf-8', errors='replace').splitlines()
        for chunk in index[path]:
            body = '\n'.join(lines[chunk['start'] - 1:min(chunk['end'], chunk['start'] + CHUNK_LINES - 1)])
            out.append((f"{path}::{chunk['name']}", f"{path} {chunk['name']}\n{body}"))
    return out


def embed(url, model, texts, batch=32, timeout=300):
    vectors = []
    for start in range(0, len(texts), batch):
        reply = llm_client._request(url + '/embeddings', {'model': model, 'input': texts[start:start + batch]},
                                    timeout=timeout)
        rows = sorted(reply['data'], key=lambda row: row['index'])
        if len(rows) != len(texts[start:start + batch]):
            raise RuntimeError(f'server returned {len(rows)} vectors for {len(texts[start:start + batch])} texts')
        for row in rows:
            norm = math.sqrt(sum(x * x for x in row['embedding'])) or 1.0
            vectors.append([x / norm for x in row['embedding']])
    return vectors


def fuse(*lists):
    """qmd's reciprocal rank fusion with a top-rank bonus: ids ordered best first."""
    scores = {}
    for ranked in lists:
        for rank, item in enumerate(ranked):
            scores[item] = scores.get(item, 0.0) + 1.0 / (RRF_K + rank + 1)
            if rank == 0:
                scores[item] += 0.05
            elif rank <= 2:
                scores[item] += 0.02
    return sorted(scores, key=lambda item: (-scores[item], item))


def keyword_ids(query, index):
    try:
        ranked, _ = agentic_code.search_rank(query, index)
    except ValueError:
        return []
    exact = [r for r in ranked if query.strip() in (r[2]['name'], r[2]['name'].rsplit('.', 1)[-1])]
    return [f"{path}::{chunk['name']}" for _, path, chunk in (exact or ranked)]


def evaluate(url, model, prefix, cases, index, texts, vectors):
    ids = [i for i, _ in texts]
    queries = embed(url, model, [prefix + c['query'] for c in cases])
    rows = []
    for case, q in zip(cases, queries):
        vector = [ids[i] for i in sorted(range(len(ids)), key=lambda i: -sum(a * b for a, b in zip(q, vectors[i])))]
        keyword = keyword_ids(case['query'], index)
        routes = {'keyword': keyword, 'vector': vector, 'hybrid': fuse(keyword, vector)}
        rows.append({'name': case['name'], **{route: any(t in found[:case['rank']] for t in case['targets'])
                                              for route, found in routes.items()}})
    return rows


def group(name):
    return 'history' if name.startswith('history') else name.split()[1]  # history, name, meaning


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--url', default='http://127.0.0.1:8090/v1')
    parser.add_argument('--model', default='embedding')
    parser.add_argument('--query-prefix', default=QUERY_PREFIX)
    parser.add_argument('--repeat', type=int, default=1)
    parser.add_argument('--json-out')
    args = parser.parse_args()
    url = llm_client.base_url(args.url)
    llm_client.check_endpoint(url)
    paths = [suite.CORPUS_ROOT / p for p in suite.CORPUS]
    index, _ = agentic_code.search_index(paths)
    index = {str(Path(p).relative_to(suite.CORPUS_ROOT)): chunks for p, chunks in index.items()}
    cases = [c for c in suite.load_cases() if any(suite.exists(t) for t in c['targets'])]
    texts = chunk_texts(index)
    runs = []
    for number in range(args.repeat):
        vectors = embed(url, args.model, [t for _, t in texts])
        rows = evaluate(url, args.model, args.query_prefix, cases, index, texts, vectors)
        runs.append(rows)
        totals = {}
        for row in rows:
            for route in ('keyword', 'vector', 'hybrid'):
                key = (group(row['name']), route)
                totals[key] = totals.get(key, 0) + row[route]
        sizes = {g: sum(1 for r in rows if group(r['name']) == g) for g in ('history', 'name', 'meaning')}
        print(f'run {number + 1}: ' + '; '.join(
            f"{route} " + ' '.join(f"{g} {totals.get((g, route), 0)}/{sizes[g]}" for g in sizes)
            for route in ('keyword', 'vector', 'hybrid')))
        lost = [r['name'] for r in rows if r['keyword'] and not r['hybrid']]
        if lost:
            print(f'  hybrid loses what keyword finds: {", ".join(lost)}')
    if args.json_out:
        Path(args.json_out).write_text(json.dumps({'model': args.model, 'url': url, 'runs': runs}))
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except ValueError as error:  # check_endpoint: a remote or malformed URL
        print(f'embed_eval: {error}', file=sys.stderr)
        sys.exit(2)
    except (OSError, RuntimeError, KeyError) as error:  # URLError is an OSError
        print(f'embed_eval: embedding server failed: {error}', file=sys.stderr)
        sys.exit(2)
