#!/usr/bin/env python3
"""Run a benchmark, append the result to its history and fail on any regression.

    python3 benchmarks/record.py efficiency [--no-save] [--accept REASON]
    python3 benchmarks/record.py ask --model ID [--repeat N] [--against ID] [--max-slowdown 1.25]
                                     [--notes TEXT] [--no-save] [--accept REASON]
    python3 benchmarks/record.py show [--suite efficiency|ask]

efficiency: deterministic; history in benchmarks/history/efficiency.jsonl, committed with the change
it measures. Exit 1 when the run fails, a case disappears, any case's tokens rise, or the total rises.
ask: the local model on SIDEKICK_PORT. --model must be served there and is forced via ASK_MODEL.
History and the full answers of every run stay on this Mac ($AGENTIC_BENCH_HISTORY or
~/.local/state/local-agent-tools/bench-history.jsonl, answers in ask-runs/ beside it), because
models and timings are machine-specific. A case passes only when it passes in all --repeat runs.
Exit 1 when a case that passed before fails, a new case fails, or (with --against) the median time
exceeds --max-slowdown x the reference model's. Exit 2 when the evaluator or server cannot run.
--accept REASON keeps a reviewed, intended regression: it is reported, saved with the reason, exit 0.
Every row records HEAD and a fingerprint of uncommitted changes ("clean" when there are none).
"""
import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import statistics
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
TRACKED = ROOT / 'benchmarks/history/efficiency.jsonl'
LOCAL = Path(os.environ.get('AGENTIC_BENCH_HISTORY',
                            Path.home() / '.local/state/local-agent-tools/bench-history.jsonl'))
SUITES = {'efficiency': ROOT / 'benchmarks/efficiency/run.py', 'ask': ROOT / 'benchmarks/local-llm/ask_eval.py'}
NOT_SOURCE = ':(exclude)benchmarks/history'


def git(*args):
    return subprocess.run(['git', *args], cwd=ROOT, capture_output=True).stdout


def tree_fingerprint():
    """'clean', or a hash of the uncommitted diff plus untracked files, so two dirty trees differ."""
    if not git('status', '--porcelain', '--', '.', NOT_SOURCE).strip():
        return 'clean'
    h = hashlib.sha256(git('diff', 'HEAD', '--binary', '--', '.', NOT_SOURCE))
    for name in sorted(git('ls-files', '--others', '--exclude-standard', '--', '.', NOT_SOURCE).decode().splitlines()):
        h.update(name.encode())
        path = ROOT / name
        if path.is_file():
            h.update(path.read_bytes())
    return h.hexdigest()[:12]


def load(path):
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def machine():
    def sysctl(key):
        return subprocess.run(['sysctl', '-n', key], capture_output=True, text=True).stdout.strip()
    mem = sysctl('hw.memsize')
    return {'chip': sysctl('machdep.cpu.brand_string') or platform.machine(),
            'ram_gb': int(mem) // 2**30 if mem.isdigit() else None}


def run_json(argv, env=None):
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / 'result.json'
        proc = subprocess.run([*argv, '--json-out', str(out)], cwd=ROOT, capture_output=True, text=True,
                              env={**os.environ, **(env or {})})
        if not out.exists():
            print(proc.stdout[-2000:] + proc.stderr[-2000:], file=sys.stderr)
            sys.exit(f'record: {Path(argv[1]).name} produced no result (exit {proc.returncode})')
        return json.loads(out.read_text()), proc


def efficiency(prev):
    argv = [sys.executable, str(SUITES['efficiency'])]
    if prev:  # cases may be added, never dropped
        argv += ['--min-cases', str(prev['total'])]
    data, proc = run_json(argv)
    cases = {name: c['tokens'] for name, c in data['cases'].items()}
    result = {'score_tokens': data['score_tokens'], 'correct': data['correct'], 'total': data['total'],
              'cases': cases}
    bad = [] if proc.returncode == 0 else [f'run failed (exit {proc.returncode}): ' + proc.stderr.strip()[-300:]]
    bad += [f"{name}: missing {c['missing']}" for name, c in data['cases'].items() if c['missing']]
    return result, bad + efficiency_regressions(result, prev)


def efficiency_regressions(result, prev):
    if not prev:
        return []
    old, cases = prev.get('cases', {}), result['cases']
    bad = [f'case removed: {name}' for name in old if name not in cases]
    bad += [f'{name}: tokens {old[name]} -> {cases[name]}' for name in cases if name in old and cases[name] > old[name]]
    common = [name for name in cases if name in old]
    before, now = (sum(old[n] for n in common), sum(cases[n] for n in common)) if old else \
        (prev['score_tokens'], result['score_tokens'])
    if now > before:  # over shared cases, so adding a case is not a regression
        bad.append(f'score_tokens over shared cases {before} -> {now}')
    return bad


def served(model):
    sys.path.insert(0, str(ROOT / 'bin'))
    import llm_client
    url = llm_client.base_url()
    models = llm_client.served_models(url)
    if models is None:
        print(f'record: no model server at {url}', file=sys.stderr)
        sys.exit(2)
    if model not in models:
        print(f'record: {model} is not served at {url}; served: {models}', file=sys.stderr)
        sys.exit(2)
    return url


def ask(model, repeat):
    url = served(model)
    runs = []
    for _ in range(repeat):
        data, proc = run_json([sys.executable, str(SUITES['ask'])], env={'ASK_MODEL': model})
        if proc.returncode not in (0, 1):
            print(proc.stderr[-2000:], file=sys.stderr)
            sys.exit(2)
        runs.append(data)
    names = [c['name'] for c in runs[0]['cases']]
    cases = {}
    for i, name in enumerate(names):
        tries = [r['cases'][i] for r in runs]
        cases[name] = {'ok': all(t['ok'] for t in tries), 'passes': sum(t['ok'] for t in tries),
                       'seconds': statistics.median(t['seconds'] for t in tries)}
    result = {'model': model, 'server': url, 'repeat': repeat,
              'passed': sum(c['ok'] for c in cases.values()), 'total': len(cases),
              'seconds': statistics.median(r['seconds'] for r in runs), 'cases': cases, **machine()}
    return result, runs


def ask_regressions(result, prev, ref, max_slowdown):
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


def show(rows, suite=None):
    for r in rows[-30:]:
        if suite and r['suite'] != suite:
            continue
        core = {k: v for k, v in r.items() if k not in ('suite', 'date', 'commit', 'tree', 'cases', 'answers', 'chip')}
        print(f"{r['date']} {r['commit']}:{r.get('tree', '?')} {r['suite']:<10} {json.dumps(core)}")


def main():
    p = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    p.add_argument('suite', choices=['efficiency', 'ask', 'show'])
    p.add_argument('--model', help='served model id (ask)')
    p.add_argument('--repeat', type=int, default=1, help='ask runs; a case passes only if it passes in all')
    p.add_argument('--against', help='reference model id with an earlier ask record (promotion check)')
    p.add_argument('--max-slowdown', type=float, default=1.25)
    p.add_argument('--notes', help='free text: quant, revision, server flags')
    p.add_argument('--accept', metavar='REASON', help='record an intended regression with its reason')
    p.add_argument('--suite', dest='only', help='filter for show')
    p.add_argument('--no-save', action='store_true', help='compare only; do not append')
    a = p.parse_args()

    if a.suite == 'show':
        show(load(TRACKED) + load(LOCAL), a.only)
        return 0
    path = TRACKED if a.suite == 'efficiency' else LOCAL
    rows = [r for r in load(path) if r['suite'] == a.suite]
    known, runs = [], None
    if a.suite == 'efficiency':
        prev = rows[-1] if rows else None
        result, bad = efficiency(prev)
    else:
        if not a.model:
            p.error('ask needs --model')
        same = [r for r in rows if r.get('model') == a.model and 'cases' in r]
        refs = [r for r in rows if r.get('model') == a.against and 'cases' in r] if a.against else []
        if a.against and not refs:
            print(f'record: no ask record for {a.against}; record it first', file=sys.stderr)
            return 2
        prev = same[-1] if same else None
        result, runs = ask(a.model, a.repeat)
        bad, known = ask_regressions(result, prev, refs[-1] if refs else None, a.max_slowdown)
        if a.notes:
            result['notes'] = a.notes
    record = {'suite': a.suite, 'date': datetime.date.today().isoformat(),
              'commit': git('rev-parse', '--short', 'HEAD').decode().strip(), 'tree': tree_fingerprint(),
              'suite_hash': hashlib.sha256(SUITES[a.suite].read_bytes()).hexdigest()[:10], **result}
    if bad and a.accept:
        record['accepted'] = {'reason': a.accept, 'regressions': bad}
    if not a.no_save:
        if runs is not None:  # keep every answer for review, beside the local history
            out = path.parent / 'ask-runs' / f"{record['date']}-{re.sub(r'[^A-Za-z0-9.]+', '_', a.model)}-{record['tree']}.json"
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps(runs, indent=1))
            record['answers'] = str(out)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('a') as f:
            f.write(json.dumps(record) + '\n')
    core = {k: v for k, v in record.items() if k != 'cases'}
    print(json.dumps(core))
    print('previous: ' + (json.dumps({k: v for k, v in prev.items() if k != 'cases'}) if prev else 'none'))
    print('saved' if not a.no_save else 'not saved (--no-save)')
    for name in known:
        print(f'known failure (failed in the previous record too): {name}')
    for b in bad:
        print(('ACCEPTED ' if a.accept else 'REGRESSION ') + b, file=sys.stderr)
    return 0 if not bad or a.accept else 1


if __name__ == '__main__':
    sys.exit(main())
