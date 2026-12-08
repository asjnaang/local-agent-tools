#!/usr/bin/env python3
"""Run a benchmark, compare it case by case with a reference run and fail on any regression.

    python3 benchmarks/record.py efficiency|traps [--base REF] [--no-save] [--accept REASON]
    python3 benchmarks/record.py ask|traps-model --model ID [--repeat N] [--against ID]
                                 [--max-slowdown 1.25] [--notes TEXT] [--no-save] [--accept REASON]
    python3 benchmarks/record.py show [--suite SUITE]

Suites: efficiency (tool output tokens on fixtures; every case must pass), traps (files built to fool
agents and tools; a case failing in the reference is a known failure), ask and traps-model (answers
of the local model on SIDEKICK_PORT; --model must be served and is forced via ASK_MODEL).

Reference: with --base REF (deterministic suites), the current benchmark also runs against the
tools at REF in a temporary git worktree on this machine, so the comparison is paired and needs no
shared history; CI uses this. Otherwise the last kept row (no regressions, or accepted) for the suite and model is used;
a rejected run is saved for review but never becomes the reference.
Results stay on this machine in temp/benchmarks/ (gitignored; override AGENTIC_BENCH_DIR): runs
differ per Mac, so they are never committed. Answers of model runs are kept beside them.

Exit 1 on a regression: a case that passed in the reference fails (or is skipped), a reference
case disappears, a new case fails, any case that passes in both costs more tokens, the total over
shared passing cases rises, every failure in the strict efficiency suite, or (with --against) a case
passing on the reference model fails or the median time exceeds --max-slowdown x the reference.
Exit 2 when the suite, server or base cannot run. --accept REASON records an intended, reviewed
regression with its reason and exits 0; it is not a way past a failure.
"""
import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import statistics
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
HISTORY = Path(os.environ.get('AGENTIC_BENCH_DIR') or ROOT / 'temp/benchmarks')
SUITES = {  # name: (script relative to the repo, extra args, kind)
    'efficiency': ('benchmarks/efficiency/run.py', [], 'strict'),
    'traps': ('benchmarks/traps/run.py', ['--group', 'tool'], 'tokens'),
    'ask': ('benchmarks/local-llm/ask_eval.py', [], 'model'),
    'traps-model': ('benchmarks/traps/run.py', ['--group', 'model'], 'model'),
}


def git(*args, cwd=ROOT):
    return subprocess.run(['git', *args], cwd=cwd, capture_output=True).stdout


def tree_fingerprint():
    """'clean', or a hash of the uncommitted diff plus untracked files, so two dirty trees differ."""
    if not git('status', '--porcelain').strip():
        return 'clean'
    h = hashlib.sha256(git('diff', 'HEAD', '--binary'))
    for name in sorted(git('ls-files', '--others', '--exclude-standard').decode().splitlines()):
        h.update(name.encode())
        if (ROOT / name).is_file():
            h.update((ROOT / name).read_bytes())
    return h.hexdigest()[:12]


def load(path):
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def kept(rows):
    """Rows that may serve as a reference: no regressions, or accepted with a reason."""
    return [r for r in rows if not r.get('regressions') or r.get('accepted')]


def machine():
    def sysctl(key):
        return subprocess.run(['sysctl', '-n', key], capture_output=True, text=True).stdout.strip()
    mem = sysctl('hw.memsize')
    return {'chip': sysctl('machdep.cpu.brand_string') or platform.machine(),
            'ram_gb': int(mem) // 2**30 if mem.isdigit() else None}


def run_suite(suite, root=ROOT, env=None):
    script, extra, _ = SUITES[suite]
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / 'result.json'
        shared = {}  # built, gitignored helpers: a base worktree lacks them, so both runs use this tree's
        native = ROOT / 'artifacts/native-vision'
        if native.is_file() and 'AGENTIC_MEDIA_NATIVE' not in os.environ:
            shared['AGENTIC_MEDIA_NATIVE'] = str(native)
        proc = subprocess.run([sys.executable, str(root / script), *extra, '--json-out', str(out)], cwd=root,
                              capture_output=True, text=True, env={**os.environ, **shared, **(env or {})})
        if not out.exists():
            print(proc.stdout[-2000:] + proc.stderr[-2000:], file=sys.stderr)
            print(f'record: {suite} produced no result (exit {proc.returncode})', file=sys.stderr)
            sys.exit(2)
        return json.loads(out.read_text()), proc


def tool_result(data):
    """Both deterministic suites as {name: {ok, tokens, skipped}} plus totals."""
    raw = data['cases']
    if isinstance(raw, dict):  # efficiency: {name: {tokens, missing}}
        cases = {n: {'ok': not c['missing'], 'tokens': c['tokens']} for n, c in raw.items()}
    else:  # traps: [{name, ok, tokens | skipped}]
        cases = {c['name']: {'ok': c['ok'], 'tokens': c.get('tokens'), 'skipped': c.get('skipped', False)}
                 for c in raw}
    ran = [c for c in cases.values() if not c.get('skipped')]
    return {'passed': sum(c['ok'] for c in ran), 'total': len(ran),
            'score_tokens': sum(c['tokens'] or 0 for c in ran), 'cases': cases}


def base_result(suite, ref):
    """Run the current benchmark against the tools at REF, in a throwaway worktree."""
    sha = git('rev-parse', '--verify', '--quiet', ref + '^{commit}').decode().strip()
    if not sha:
        print(f'record: unknown base {ref}', file=sys.stderr)
        sys.exit(2)
    work = Path(tempfile.mkdtemp(prefix='bench-base-'))
    try:
        subprocess.run(['git', 'worktree', 'add', '--detach', '--force', str(work), sha], cwd=ROOT,
                       capture_output=True, check=True)
        shutil.rmtree(work / 'benchmarks', ignore_errors=True)
        shutil.copytree(ROOT / 'benchmarks', work / 'benchmarks', ignore=shutil.ignore_patterns('__pycache__'))
        data, _ = run_suite(suite, root=work)
        return {'commit': sha[:7], **tool_result(data)}
    finally:
        subprocess.run(['git', 'worktree', 'remove', '--force', str(work)], cwd=ROOT, capture_output=True)
        shutil.rmtree(work, ignore_errors=True)


def tool_regressions(result, prev, strict):
    bad, known = [], []
    cases, old = result['cases'], (prev or {}).get('cases', {})

    def passed_before(name):
        o = old.get(name)
        return bool(o and o['ok'] and not o.get('skipped'))

    for name, c in cases.items():
        if c.get('skipped'):
            if passed_before(name):
                bad.append(f'{name}: passed in the reference, skipped now')
            continue
        if not c['ok']:
            if strict:
                bad.append(f'{name}: fails')
            elif passed_before(name):
                bad.append(f'{name}: passed in the reference, fails now')
            elif name in old and not old[name]['ok']:
                known.append(name)
            else:
                bad.append(f'{name}: fails with no reference pass')
        elif passed_before(name) and c['tokens'] > old[name]['tokens']:
            bad.append(f"{name}: tokens {old[name]['tokens']} -> {c['tokens']}")
    bad += [f'case removed: {name}' for name in old if name not in cases]
    shared = [n for n, c in cases.items() if c['ok'] and not c.get('skipped') and passed_before(n)]
    before, now = sum(old[n]['tokens'] for n in shared), sum(cases[n]['tokens'] for n in shared)
    if now > before:
        bad.append(f'score_tokens over shared passing cases {before} -> {now}')
    return bad, known


def served(model):
    sys.path.insert(0, str(ROOT / 'bin'))
    import llm_client
    url = llm_client.base_url()
    models = llm_client.served_models(url)
    if models is None or model not in models:
        print(f'record: {model} is not served at {url}; served: {models}', file=sys.stderr)
        sys.exit(2)
    return url


def model_result(suite, model, repeat):
    url = served(model)
    runs = []
    for _ in range(repeat):
        data, proc = run_suite(suite, env={'ASK_MODEL': model})
        if proc.returncode not in (0, 1):
            print(proc.stderr[-2000:], file=sys.stderr)
            sys.exit(2)
        runs.append(data)
    cases = {}
    for i, first in enumerate(runs[0]['cases']):
        tries = [r['cases'][i] for r in runs]
        cases[first['name']] = {'ok': all(t['ok'] for t in tries), 'passes': sum(t['ok'] for t in tries),
                                'seconds': statistics.median(t['seconds'] for t in tries)}
    return {'model': model, 'server': url, 'repeat': repeat, 'passed': sum(c['ok'] for c in cases.values()),
            'total': len(cases), 'seconds': statistics.median(r['seconds'] for r in runs), 'cases': cases,
            **machine()}, runs


def model_regressions(result, prev, ref, max_slowdown):
    bad, known = [], []
    before = prev['cases'] if prev else {}
    for name, c in result['cases'].items():
        if c['ok']:
            continue
        if name in before and not before[name]['ok']:
            known.append(name)
        elif name in before:
            bad.append(f'{name}: passed before, fails now ({c["passes"]}/{result["repeat"]})')
        else:
            bad.append(f'{name}: fails ({c["passes"]}/{result["repeat"]}) with no earlier pass to compare')
    if ref:
        for name, c in ref['cases'].items():
            if c['ok'] and not result['cases'].get(name, {}).get('ok'):
                bad.append(f"{name}: passes on {ref['model']}, not on {result['model']}")
        if result['seconds'] > max_slowdown * ref['seconds']:
            bad.append(f"median {result['seconds']}s > {max_slowdown} x {ref['model']} {ref['seconds']}s")
    return bad, known


def show(suite=None):
    for path in sorted(HISTORY.glob('*.jsonl')):
        for r in load(path)[-30:]:
            if suite and r['suite'] != suite:
                continue
            core = {k: v for k, v in r.items() if k not in ('suite', 'date', 'commit', 'tree', 'cases', 'answers')}
            print(f"{r['date']} {r['commit']}:{r.get('tree', '?')} {r['suite']:<11} {json.dumps(core)}")


def shown(path):
    return path.relative_to(ROOT) if path.is_relative_to(ROOT) else path


def main():
    p = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    p.add_argument('suite', choices=[*SUITES, 'show'])
    p.add_argument('--base', metavar='REF', help='deterministic suites: paired run against the tools at REF')
    p.add_argument('--model', help='served model id (model suites)')
    p.add_argument('--repeat', type=int, default=1, help='model runs; a case passes only if it passes in all')
    p.add_argument('--against', help='reference model id with an earlier saved run (promotion check)')
    p.add_argument('--max-slowdown', type=float, default=1.25)
    p.add_argument('--notes', help='free text: quant, revision, server flags')
    p.add_argument('--accept', metavar='REASON', help='record an intended regression with its reason')
    p.add_argument('--suite', dest='only', help='filter for show')
    p.add_argument('--no-save', action='store_true', help='compare only; do not append')
    a = p.parse_args()

    if a.suite == 'show':
        show(a.only)
        return 0
    kind = SUITES[a.suite][2]
    path = HISTORY / f'{a.suite}.jsonl'
    rows = kept(load(path))
    known, runs = [], None
    if kind == 'model':
        if not a.model:
            p.error(f'{a.suite} needs --model')
        same = [r for r in rows if r.get('model') == a.model]
        refs = [r for r in rows if r.get('model') == a.against] if a.against else []
        if a.against and not refs:
            print(f'record: no saved {a.suite} run for {a.against}; record it first', file=sys.stderr)
            return 2
        prev = same[-1] if same else None
        result, runs = model_result(a.suite, a.model, a.repeat)
        bad, known = model_regressions(result, prev, refs[-1] if refs else None, a.max_slowdown)
        if a.notes:
            result['notes'] = a.notes
    else:
        prev = base_result(a.suite, a.base) if a.base else (rows[-1] if rows else None)
        data, proc = run_suite(a.suite)
        result = tool_result(data)
        bad, known = tool_regressions(result, prev, kind == 'strict')
        if proc.returncode not in (0, 1):
            bad.append(f'suite exited {proc.returncode}: ' + proc.stderr.strip()[-300:])
    record = {'suite': a.suite, 'date': datetime.date.today().isoformat(),
              'commit': git('rev-parse', '--short', 'HEAD').decode().strip(), 'tree': tree_fingerprint(),
              'suite_hash': hashlib.sha256((ROOT / SUITES[a.suite][0]).read_bytes()).hexdigest()[:10], **result}
    if a.base:
        record['base'] = prev['commit']
    record['regressions'] = bad
    if bad and a.accept:
        record['accepted'] = {'reason': a.accept}
    if not a.no_save:
        HISTORY.mkdir(parents=True, exist_ok=True)
        if runs is not None:  # keep every answer for review
            name = re.sub(r'[^A-Za-z0-9.]+', '_', a.model)
            out = HISTORY / 'answers' / f"{record['date']}-{a.suite}-{name}-{record['tree']}.json"
            out.parent.mkdir(exist_ok=True)
            out.write_text(json.dumps(runs, indent=1))
            record['answers'] = str(shown(out))
        with path.open('a') as f:
            f.write(json.dumps(record) + '\n')
    print(json.dumps({k: v for k, v in record.items() if k != 'cases'}))
    ref = {k: v for k, v in prev.items() if k != 'cases'} if prev else None
    print(('base: ' if a.base else 'previous: ') + (json.dumps(ref) if ref else 'none'))
    print('not saved (--no-save)' if a.no_save else f'saved to {shown(path)}')
    for name in known:
        print(f'known failure (fails in the reference too): {name}')
    for name, c in result['cases'].items():
        if c.get('skipped'):
            print(f'skipped (tool missing on this machine): {name}')
    for b in bad:
        print(('ACCEPTED ' if a.accept else 'REGRESSION ') + b, file=sys.stderr)
    return 0 if not bad or a.accept else 1


if __name__ == '__main__':
    sys.exit(main())
