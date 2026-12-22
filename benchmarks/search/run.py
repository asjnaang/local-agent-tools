#!/usr/bin/env python3
"""Search benchmark: can one call find the code a plain description is about?

Cases: `cases.json` (commit subjects from this repo's history, see make_cases.py) and `traps.json` (hand-written).
The corpus is this tree's bin/ and scripts/. A case passes when a target definition is among the first `rank`
results (5 unless the case says otherwise); tokens are the characters/4 of the text an agent reads.

The route is `agentic-code search` when this tree has it, else the route an agent had before it: `rg -n -i` on the
query's words over the tracked files in path order (done in Python, so it needs no ripgrep), with results taken
as the distinct enclosing functions in output order. So `record.py search --base`
compares the new command with grep on the same cases. A case whose target no longer exists in this tree is skipped.

    python3 benchmarks/search/run.py [--verbose] [--compare] [--route search|rg] [--json-out FILE] [--min-cases N]
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
from defs import enclosing, python_defs  # noqa: E402

CORPUS = ('bin', 'scripts')
CODE = ROOT / 'bin' / 'agentic_code.py'
PIN = json.loads((HERE / 'cases.json').read_text())['generated_at']


def corpus_root():
    """bin/ and scripts/ as they were at PIN (cases.json's generated_at), so the suite measures the search tool,
    not the growth of this repo. --live searches this tree instead."""
    if '--live' in sys.argv:
        return ROOT
    import atexit, shutil, tempfile
    work = Path(tempfile.mkdtemp(prefix='search-corpus-'))
    atexit.register(shutil.rmtree, work, ignore_errors=True)
    tar = subprocess.run(['git', 'archive', PIN, '--', *CORPUS], cwd=ROOT, capture_output=True, check=True).stdout
    subprocess.run(['tar', '-x', '-C', str(work)], input=tar, check=True)
    return work


CORPUS_ROOT = corpus_root()
STOP = set('a an and are as at be by for from in into is it its no not of on once only or than that the their '
           'this to when with'.split())


def load_cases():
    history = json.loads((HERE / 'cases.json').read_text())['cases']
    traps = json.loads((HERE / 'traps.json').read_text())['cases']
    return ([{'name': f"history {c['commit']}", 'query': c['query'], 'targets': c['targets'], 'rank': 5}
             for c in history] +
            [{'name': f"trap {c['id']}", 'query': c['query'], 'targets': c['targets'], 'rank': c['rank']}
             for c in traps])


_defs = {}


def defs_of(path):
    if path not in _defs:
        file = CORPUS_ROOT / path
        _defs[path] = python_defs(file.read_text(encoding='utf-8', errors='replace')) if file.is_file() else []
    return _defs[path]


def exists(target):
    path, name = target.split('::', 1)
    return any(n == name for n, _, _ in defs_of(path))


def has_search():
    return subprocess.run([sys.executable, str(CODE), 'search', '--help'], cwd=ROOT,
                          capture_output=True).returncode == 0


def search_route(query, limit):
    base = [sys.executable, str(CODE), 'search', '--limit', str(limit), '--', query, *CORPUS]
    text = subprocess.run(base, cwd=CORPUS_ROOT, capture_output=True, text=True, timeout=300).stdout
    proc = subprocess.run(base[:3] + ['--json'] + base[3:], cwd=CORPUS_ROOT, capture_output=True, text=True, timeout=300)
    try:
        found = [f"{r['path']}::{r['name']}" for r in json.loads(proc.stdout)['results']]
    except (ValueError, KeyError) as error:
        raise RuntimeError(f'search gave no JSON (exit {proc.returncode}): {proc.stderr[-300:]}') from error
    return found, text


def rg_route(query):
    """What `rg -n -i -e WORD ... bin scripts --sort path` prints, in plain Python over the tracked files, so the
    reference route runs the same on any machine (CI runners have no ripgrep)."""
    words = [w for w in re.findall(r'[a-z0-9][a-z0-9_-]{2,}', query.lower()) if w not in STOP] or [query.lower()]
    files = [str(f.relative_to(CORPUS_ROOT)) for d in CORPUS for f in (CORPUS_ROOT / d).rglob('*') if f.is_file()]
    lines, found = [], []
    for path in sorted(files):
        try:
            text = (CORPUS_ROOT / path).read_text(encoding='utf-8')
        except (OSError, UnicodeDecodeError):
            continue  # rg skips binary files too
        for number, line in enumerate(text.splitlines(), 1):
            low = line.lower()
            if any(w in low for w in words):
                lines.append(f'{path}:{number}:{line}')
                name = enclosing(defs_of(path), number) if path.endswith('.py') else None
                target = name and f'{path}::{name}'
                if target and target not in found:
                    found.append(target)
    return found, '\n'.join(lines) + ('\n' if lines else '')


def score(case, route):
    if not any(exists(t) for t in case['targets']):
        return {'name': case['name'], 'ok': False, 'skipped': True, 'tokens': None, 'error': 'target gone'}
    try:
        found, text = search_route(case['query'], 10) if route == 'search' else rg_route(case['query'])
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as error:
        return {'name': case['name'], 'ok': False, 'tokens': 0, 'error': str(error)[:200]}
    top = found[:case['rank']]
    hit = next((i + 1 for i, f in enumerate(found) if f in case['targets']), None)
    return {'name': case['name'], 'ok': any(t in top for t in case['targets']), 'tokens': len(text) // 4,
            'rank': hit}


def option(name, default=None):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def main():
    route = option('--route') or ('search' if has_search() else 'rg')
    cases = load_cases()
    results = [score(c, route) for c in cases]
    ran = [r for r in results if not r.get('skipped')]
    correct = sum(r['ok'] for r in ran)
    tokens = sum(r['tokens'] or 0 for r in ran)
    if '--verbose' in sys.argv or '--compare' in sys.argv:
        other = {c['name']: score(c, 'rg') for c in cases} if '--compare' in sys.argv and route != 'rg' else {}
        for case, r in zip(cases, results):
            mark = 'skip' if r.get('skipped') else ('ok  ' if r['ok'] else 'MISS')
            extra = ''
            if case['name'] in other:
                o = other[case['name']]
                extra = f"   rg: {'ok' if o['ok'] else 'miss'} {o['tokens']}"
            print(f"{mark} {r['tokens'] or 0:>6} rank={r.get('rank')} {case['name']}: {case['query'][:60]}{extra}")
        if other:
            o_ran = [o for o in other.values() if not o.get('skipped')]
            print(f"rg route: {sum(o['ok'] for o in o_ran)}/{len(o_ran)} correct, "
                  f"{sum(o['tokens'] or 0 for o in o_ran)} tokens")
    print(f'route={route} score_tokens={tokens} correct={correct}/{len(ran)} skipped={len(results) - len(ran)}')
    out = option('--json-out')
    if out:
        Path(out).write_text(json.dumps({'route': route, 'score_tokens': tokens, 'correct': correct,
                                         'total': len(ran), 'cases': results}))
    need = option('--min-cases')
    if need and len(ran) < int(need):
        print(f'only {len(ran)} cases ran; expected at least {need}', file=sys.stderr)
        return 1
    return 0 if correct == len(ran) else 1


if __name__ == '__main__':
    sys.exit(main())
