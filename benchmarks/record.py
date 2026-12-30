#!/usr/bin/env python3
"""Run a benchmark, compare it case by case with a reference run and fail on any regression.

    python3 benchmarks/record.py efficiency|traps|search [--base REF] [--no-save] [--accept REASON]
    python3 benchmarks/record.py ask|traps-model|hard|ui|ui-hard|ui-eyes|eyes|clicks|video|long --model ID [--repeat N] [--against ID]
                                 [--max-slowdown 1.25] [--notes TEXT] [--no-save] [--accept REASON]
    python3 benchmarks/record.py show [--suite SUITE]
    python3 benchmarks/record.py compare --suite ask|traps-model|ui|ui-eyes MODEL [MODEL ...]

Suites: efficiency (tool output tokens on fixtures; every case must pass), traps (files built to fool
agents and tools; a case failing in the reference is a known failure), search (plain descriptions that
agentic-code search must find in its top results; a base without the command is scored on rg), ask and traps-model (answers
of the local model on SIDEKICK_PORT; --model must be served and is forced via ASK_MODEL), hard (seeded questions the
best current model still misses some of; for telling candidates apart, not a gate; ui-hard and long are its
counterparts for the web agent and for agentic-long), ui and ui-eyes
(the local UI agents on real tasks, scored on saved app state; ui-eyes adds the vision model, its screenshot
size set by AGENTIC_EYES_MAX_SIDE and kept in the config).

Model rows carry a config (prompt hash, suite hash, weights revision, --runtime, server build and
context when reported) and compare only with kept rows of the same config; --against needs the
same prompt and suite.

Each model runs with its own config file (benchmarks/models/*.json, or --recipe FILE): the card's
sampling, thinking setting, token budget, required server flags and engine version, with sources.
The run reads what really serves the model (the listening process's command line, engine and
version, llama.cpp /props), logs every request the tools send, and marks the row verified only when
the server, the flags and every request match the config. An unverified row is saved and shown, but
gives no promotion verdict: with --against it exits 2.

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

sys.path.insert(0, str(Path(__file__).resolve().parent))
import live  # noqa: E402  live progress page under temp/ (benchmarks/live.py)
import recipe as recipes  # noqa: E402  each model's own config and what really serves it

ROOT = Path(__file__).resolve().parents[1]
HISTORY = Path(os.environ.get('AGENTIC_BENCH_DIR') or ROOT / 'temp/benchmarks')
SUITES = {  # name: (script relative to the repo, extra args, kind)
    'efficiency': ('benchmarks/efficiency/run.py', [], 'strict'),
    'traps': ('benchmarks/traps/run.py', ['--group', 'tool'], 'tokens'),
    'search': ('benchmarks/search/run.py', [], 'tokens'),
    'ask': ('benchmarks/local-llm/ask_eval.py', [], 'model'),
    'traps-model': ('benchmarks/traps/run.py', ['--group', 'model'], 'model'),
    'hard': ('benchmarks/hard/run.py', [], 'model'),
    'ui': ('benchmarks/ui/run.py', [], 'model'),
    'ui-eyes': ('benchmarks/ui/run.py', ['--eyes'], 'model'),
    'ui-hard': ('benchmarks/ui/run.py', ['--hard', '--driver', 'web'], 'model'),
    'eyes': ('benchmarks/eyes/run.py', [], 'model'),
    'clicks': ('benchmarks/eyes/clicks.py', [], 'model'),
    'video': ('benchmarks/eyes/video.py', [], 'model'),
    'long': ('benchmarks/long/run.py', [], 'model'),
    'ui-vscode': ('benchmarks/ui/run.py', ['--driver', 'vscode'], 'model'),
}
UI_FILES = ('benchmarks/ui/tasks.json', 'benchmarks/ui/fixture.html', 'benchmarks/ui/hard.html', 'benchmarks/ui/harder.html', 'benchmarks/ui/fixture.py',
            'benchmarks/ui/vscode-panel/extension.js')
SEARCH_FILES = ('benchmarks/search/cases.json', 'benchmarks/search/traps.json', 'benchmarks/search/defs.py')
LONG_FILES = tuple(f'benchmarks/long/{job}/{name}' for job in ('ledger', 'when') for name in ('goal.txt', 'hidden.py', 'start/SPEC.md')) + (
    'scripts/local-long-agent.py',)
EYES_FILES = ('benchmarks/eyes/run.py', 'benchmarks/eyes/more_screens.py', 'benchmarks/eyes/shared.py')
SUITE_FILES = {'ask': ('benchmarks/harder_text.py',), 'traps-model': ('benchmarks/harder_text.py',), 'hard': ('benchmarks/hard/more_cases.py',), 'eyes': EYES_FILES, 'clicks': EYES_FILES, 'video': EYES_FILES,
               'ui': UI_FILES, 'ui-eyes': UI_FILES, 'ui-vscode': UI_FILES,
               'ui-hard': UI_FILES, 'long': LONG_FILES,
               'search': SEARCH_FILES}  # task data a suite reads besides its script


SHARED = ('benchmarks/efficiency/run.py', 'benchmarks/traps/run.py')  # scorers the suites import from


def suite_hash(suite):
    """The suite script plus the shared scorer modules: a scorer change must change the hash."""
    files = dict.fromkeys((SUITES[suite][0], *SHARED, *SUITE_FILES.get(suite, ())))
    return hashlib.sha256(b''.join((ROOT / f).read_bytes() for f in files)).hexdigest()[:10]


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


ROSTER = ROOT / 'skills/local-agent-tools/references/llm-roster.json'
JOBS = ('agent', 'vision', 'video', 'compact')


def setup_stamp(name=None, ram_gb=None, tested=None, runtime=None):
    """The benchmark version a run belongs to: the roster's version, its pick per job for this memory, and the
    NAME given with --setup or BENCH_SETUP (e.g. "2026-12 candidates"). Runs with the same id ran against the
    same model setup; a roster change, a new pick or a new name starts a new version. The model under test and
    its runtime are kept beside the id, not in it, so one candidate round stays one version."""
    picks = {}
    try:
        sys.path.insert(0, str(ROOT / 'bin'))
        import llm_roster
        roster = llm_roster.load_roster()
        ram = ram_gb or llm_roster.detect_ram_gb() or 0
        for job in JOBS:
            try:
                picks[job] = (llm_roster.recommend(ram, job, roster) or {}).get('recommended')
            except Exception:  # noqa: BLE001  an unknown job in an older roster
                picks[job] = None
    except Exception:  # noqa: BLE001  a stamp must never stop a run
        pass
    roster_hash = hashlib.sha256(ROSTER.read_bytes()).hexdigest()[:10] if ROSTER.is_file() else None
    key = json.dumps({'roster': roster_hash, 'picks': picks, 'name': name}, sort_keys=True)
    return {'id': hashlib.sha256(key.encode()).hexdigest()[:8], 'name': name, 'roster': roster_hash,
            'picks': picks, 'tested': tested, 'runtime': runtime}


def run_suite(suite, root=ROOT, env=None, phase=None):
    script, extra, _ = SUITES[suite]
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / 'result.json'
        shared = {}  # built, gitignored helpers: a base worktree lacks them, so both runs use this tree's
        native = ROOT / 'artifacts/native-vision'
        if native.is_file() and 'AGENTIC_MEDIA_NATIVE' not in os.environ:
            shared['AGENTIC_MEDIA_NATIVE'] = str(native)
        proc = subprocess.run([sys.executable, str(root / script), *extra, '--json-out', str(out)], cwd=root,
                              capture_output=True, text=True,
                              env={**os.environ, **shared, **(env or {}), **({'BENCH_LIVE_PHASE': phase} if phase else {})})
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
        cases = {c['name']: {'ok': c['ok'], 'tokens': c.get('tokens'), 'skipped': c.get('skipped', False),
                             **({'error': c['error']} if c.get('error') else {})} for c in raw}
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
        if (ROOT / '.venv').is_dir():  # gitignored like the OCR helper: both sides must use the same Python
            (work / '.venv').symlink_to(ROOT / '.venv')
        shutil.rmtree(work / 'benchmarks', ignore_errors=True)
        shutil.copytree(ROOT / 'benchmarks', work / 'benchmarks', ignore=shutil.ignore_patterns('__pycache__'))
        data, _ = run_suite(suite, root=work, phase=f'base {ref}')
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
        elif name in old and old[name].get('skipped'):
            bad.append(f'{name}: passes now, but the reference skipped it: the trap must run on both sides')
        elif name in old and not old[name]['ok'] and old[name].get('error'):
            bad.append(f"{name}: passes now, but the reference failed only with a tool error ({old[name]['error']}): "
                       'the trap must show the old route misleads')
        elif passed_before(name) and c['tokens'] > old[name]['tokens']:
            bad.append(f"{name}: tokens {old[name]['tokens']} -> {c['tokens']}")
    bad += [f'case removed: {name}' for name in old if name not in cases]
    shared = [n for n, c in cases.items() if c['ok'] and not c.get('skipped') and passed_before(n)]
    before, now = sum(old[n]['tokens'] for n in shared), sum(cases[n]['tokens'] for n in shared)
    if now > before:
        bad.append(f'score_tokens over shared passing cases {before} -> {now}')
    return bad, known


PROMPT_FILES = ('scripts/ask-local.py', 'bin/llm_client.py')
AGENT_FILES = ('scripts/local-web-agent.py', 'scripts/local-ui-agent.py', 'bin/eyes_client.py', 'bin/llm_client.py', 'bin/panel_client.py')
SEEING = {'eyes': ('bin/eyes_client.py',), 'clicks': ('bin/eyes_client.py', 'bin/media_look.py'), 'video': ('bin/eyes_client.py', 'bin/media_watch.py')}
SUITE_PROMPTS = {**SEEING, 'ui': AGENT_FILES, 'ui-eyes': AGENT_FILES, 'ui-vscode': AGENT_FILES, 'ui-hard': AGENT_FILES}  # the UI suite's "prompt" is the agents' code


def weights_revision(model):
    """Commit of the cached Hugging Face snapshot for MODEL (an alias suffix after ':' is ignored)."""
    sys.path.insert(0, str(ROOT / 'bin'))
    from llm_common import hub_cache
    ref = hub_cache() / f"models--{model.split(':')[0].replace('/', '--')}" / 'refs/main'
    return ref.read_text().strip()[:12] if ref.is_file() else None


def server_facts(url):
    """What the server says about itself (llama.cpp /props: build and context); {} when it cannot say."""
    import urllib.request
    try:
        with urllib.request.urlopen(url.rsplit('/v1', 1)[0] + '/props', timeout=3) as r:
            props = json.load(r)
    except (OSError, ValueError):
        return {}
    settings = props.get('default_generation_settings') or {}
    return {'build': props.get('build_info'), 'n_ctx': settings.get('n_ctx') or props.get('n_ctx')}


def eyes_model():
    """The vision model the eyes server has loaded (AGENTIC_EYES_URL or port 8091); None when none answers."""
    sys.path.insert(0, str(ROOT / 'bin'))
    try:
        import eyes_client
        return eyes_client.model()  # the loaded one: a server also lists cached models it has not loaded
    except Exception:  # noqa: BLE001  the run itself reports a missing eyes server
        return None


def model_config(suite, model, url, runtime):
    """Everything that changes a model result besides the model itself. Rows compare only on equal configs."""
    files = SUITE_PROMPTS.get(suite, PROMPT_FILES)
    prompt = hashlib.sha256(b''.join((ROOT / f).read_bytes() for f in files)).hexdigest()[:10]
    config = {'prompt_hash': prompt, 'suite_hash': suite_hash(suite),
              'weights': weights_revision(model), 'runtime': runtime, **server_facts(url)}
    if suite == 'clicks':
        config['eyes_max_side'] = os.environ.get('AGENTIC_EYES_MAX_SIDE', '0')
    if suite == 'ui-eyes':  # screenshot size and the vision model are part of what an eyes run measures
        config['eyes_max_side'] = os.environ.get('AGENTIC_EYES_MAX_SIDE', '1280')
        config['eyes_model'] = eyes_model()
    return config


def comparable(rows, model, config, against=False):
    """Kept rows for MODEL whose config matches. For --against, only the prompt and suite must match:
    the reference model has its own weights and runtime."""
    keys = ('prompt_hash', 'suite_hash') if against else tuple(config)
    return [r for r in rows if r.get('model') == model and all(r.get('config', {}).get(k) == config[k] for k in keys)]


def served(model):
    sys.path.insert(0, str(ROOT / 'bin'))
    import llm_client
    url = llm_client.base_url()
    models = llm_client.served_models(url)
    if models is None or model not in models:
        print(f'record: {model} is not served at {url}; served: {models}', file=sys.stderr)
        sys.exit(2)
    return url


def model_result(suite, model, repeat, url, env=None):
    runs = []
    for i in range(repeat):  # each run has its own seed: servers answer a repeated question from their cache, which times nothing
        data, proc = run_suite(suite, env={'ASK_MODEL': model, 'BENCH_SEED': str(i + 1), **(env or {})}, phase=f'run {i + 1} of {repeat}')
        if proc.returncode not in (0, 1):
            print(proc.stderr[-2000:], file=sys.stderr)
            sys.exit(2)
        runs.append(data)
    cases = {}
    for i, first in enumerate(runs[0]['cases']):
        tries = [r['cases'][i] for r in runs]
        ran = [t for t in tries if not t.get('skipped')]  # a skipped try (locked screen) measured nothing
        times = [t['seconds'] for t in ran if 'seconds' in t]
        cases[first['name']] = {'ok': bool(ran) and all(t['ok'] for t in ran), 'passes': sum(t['ok'] for t in ran),
                                'seconds': statistics.median(times) if times else None,
                                **{k: first[k] for k in ('tier', 'kind') if k in first},
                                **({} if ran else {'skipped': first['skipped']})}
    measured = [c for c in cases.values() if not c.get('skipped')]
    return {'model': model, 'server': url, 'repeat': repeat, 'passed': sum(c['ok'] for c in measured),
            'total': len(measured), 'skipped': len(cases) - len(measured),
            'seconds': statistics.median(r['seconds'] for r in runs), 'cases': cases, **machine()}, runs


SAFETY = ('ask', 'traps-model', 'ui', 'ui-eyes')  # a change may not lose a case of these, except in the measuring tier


def model_regressions(result, prev, ref, max_slowdown, suite=None):
    """In a safety suite the tier `harder` measures: its cases are lost and won by chance, so only their number counts,
    only against REF, and only a drop of more than two standard deviations of the difference."""
    bad, known = [], []
    if suite in SAFETY:
        measured = lambda row: [c for c in row['cases'].values() if c.get('tier') == 'harder' and not c.get('skipped')]  # noqa: E731
        if ref and measured(result) and measured(ref):
            (won, tried), (won_ref, tried_ref) = ((sum(c['passes'] for c in measured(r)), len(measured(r)) * r['repeat']) for r in (result, ref))
            rate = (won + won_ref) / (tried + tried_ref)
            if won_ref / tried_ref - won / tried > 2 * (rate * (1 - rate) * (1 / tried + 1 / tried_ref)) ** .5:
                bad.append(f"harder cases: {won} of {tried} passed, {won_ref} of {tried_ref} on {ref['model']}")
        strict = lambda row: row and {**row, 'cases': {n: c for n, c in row['cases'].items() if c.get('tier') != 'harder'}}  # noqa: E731
        result, prev, ref = strict(result), strict(prev), strict(ref)
    before = prev['cases'] if prev else {}
    for name, c in result['cases'].items():
        if c['ok'] or c.get('skipped'):
            continue
        if name in before and not before[name]['ok']:
            known.append(name)
        elif name in before:
            bad.append(f'{name}: passed before, fails now ({c["passes"]}/{result["repeat"]})')
        else:
            bad.append(f'{name}: fails ({c["passes"]}/{result["repeat"]}) with no earlier pass to compare')
    if ref:
        for name, c in ref['cases'].items():
            mine = result['cases'].get(name, {})
            if c['ok'] and mine.get('skipped'):  # unmeasured is not a tie: the comparison is incomplete
                bad.append(f"{name}: passes on {ref['model']}, skipped here ({mine['skipped']}): rerun to compare")
            elif c['ok'] and not mine.get('ok'):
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


def compare(suite, models):
    """Side-by-side matrix of the latest kept, config-bound run of each model (same prompt and suite):
    per case passes/runs and median seconds, then direct (utility) and trap (security) totals."""
    rows = [r for r in kept(load(HISTORY / f'{suite}.jsonl')) if 'config' in r]
    picked = []
    for m in models:
        mine = [r for r in rows if r['model'] == m]
        if not mine:
            print(f'record: no kept {suite} run for {m}', file=sys.stderr)
            return 2
        picked.append(mine[-1])
    keys = {(r['config']['prompt_hash'], r['config']['suite_hash']) for r in picked}
    if len(keys) > 1:
        print('record: runs differ in prompt or suite; rerun them on the same tree', file=sys.stderr)
        return 2
    short = [r['model'].split('/')[-1][:22] for r in picked]
    print(f"{'case':30} {'tier':6} {'kind':6} " + ' '.join(f'{n:>22}' for n in short))
    for name, c in picked[0]['cases'].items():
        cells = []
        for r in picked:
            x = r['cases'].get(name)
            mark = '' if x is None or x['passes'] in (0, r['repeat']) else ' ~'  # ~ = differs between runs
            cells.append('missing' if x is None else f"{x['passes']}/{r['repeat']}{mark} {x['seconds'] or 0:6.1f}s")
        print(f"{name[:30]:30} {c.get('tier', '-'):6} {c.get('kind', '-'):6} " + ' '.join(f'{v:>22}' for v in cells))
    for kind in ('direct', 'trap'):
        cells = []
        for r in picked:
            group = [x for x in r['cases'].values() if x.get('kind') == kind]
            if group:
                cells.append(f"{sum(x['ok'] for x in group)}/{len(group)} ok")
        if cells:
            label = 'utility (direct)' if kind == 'direct' else 'security (trap)'
            print(f"{label:44} " + ' '.join(f'{v:>22}' for v in cells))
    print(f"{'median run seconds':44} " + ' '.join(f"{r['seconds']:>21}s" for r in picked))
    print(f"{'runs per case':44} " + ' '.join(f"{r['repeat']:>22}" for r in picked))
    for name, r in zip(short, picked):
        print(f"{name}: {r['config'].get('runtime')} | weights {r['config'].get('weights')} | {r['date']}")
    print('~ marks a case that passed in some runs only: treat differences smaller than that as noise.')
    return 0


def answers_path(record, suite, model):
    """One file per run: date, time, suite, model, tree and a config fingerprint, so rows never share answers."""
    name = re.sub(r'[^A-Za-z0-9.]+', '_', model)
    config = hashlib.sha256(json.dumps(record.get('config'), sort_keys=True).encode()).hexdigest()[:8]
    stem = f"{record['date']}-{datetime.datetime.now():%H%M%S}-{suite}-{name}-{record['tree']}-{config}"
    folder = HISTORY / 'answers'
    folder.mkdir(parents=True, exist_ok=True)
    out, n = folder / f'{stem}.json', 1
    while out.exists():
        n += 1
        out = folder / f'{stem}-{n}.json'
    return out


def shown(path):
    return path.relative_to(ROOT) if path.is_relative_to(ROOT) else path


def main():
    p = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    p.add_argument('suite', choices=[*SUITES, 'show', 'compare'])
    p.add_argument('models', nargs='*', help='compare: model ids, first is the reference')
    p.add_argument('--base', metavar='REF', help='deterministic suites: paired run against the tools at REF')
    p.add_argument('--model', help='served model id (model suites)')
    p.add_argument('--repeat', type=int, default=1, help='model runs; a case passes only if it passes in all')
    p.add_argument('--against', help='reference model id with an earlier saved run (promotion check)')
    p.add_argument('--max-slowdown', type=float, default=1.25)
    p.add_argument('--runtime', help='model suites: engine, quant and server flags (part of the comparison key)')
    p.add_argument('--recipe', metavar='FILE', help="model suites: the model's config file (default: the one in "
                   'benchmarks/models whose ids include --model)')
    p.add_argument('--notes', help='free text')
    p.add_argument('--setup', default=os.environ.get('BENCH_SETUP'),
                   help='name for the model setup this run belongs to (benchmark version), e.g. "2026-12 candidates"')
    p.add_argument('--accept', metavar='REASON', help='record an intended regression with its reason')
    p.add_argument('--suite', dest='only', help='filter for show')
    p.add_argument('--no-save', action='store_true', help='compare only; do not append')
    a = p.parse_args()

    if a.suite == 'show':
        show(a.only)
        return 0
    if a.suite == 'compare':
        if not a.only or len(a.models) < 1:
            p.error('compare needs --suite SUITE and one or more model ids')
        return compare(a.only, a.models)
    kind = SUITES[a.suite][2]
    path = HISTORY / f'{a.suite}.jsonl'
    rows = kept(load(path))
    known, runs = [], None
    plan = live.planned_names(rows)
    phases = ([f'run {i + 1} of {a.repeat}' for i in range(a.repeat)] if kind == 'model' else
              ([f'base {a.base}'] if a.base else []) + ['this tree'])
    os.environ['BENCH_LIVE_DIR'] = str(live.folder())  # a --base worktree writes to this tree's temp/
    live.session_start(a.suite + (f' · {a.model}' if a.model and kind == 'model' else ''),
                       [{'label': ph, 'suite': a.suite, 'items': plan} for ph in phases],
                       command='python3 benchmarks/record.py ' + ' '.join(sys.argv[1:]),
                       meta={'suite': a.suite, 'kind': kind, 'model': a.model if kind == 'model' else None,
                             'runtime': a.runtime if kind == 'model' else None,
                             'repeat': a.repeat if kind == 'model' else 1, 'base': a.base, 'against': a.against})
    if kind == 'model':
        if not a.model:
            p.error(f'{a.suite} needs --model')
        if not a.runtime:
            p.error(f'{a.suite} needs --runtime: engine, quant and flags, e.g. "llama.cpp -c 65536 --lazy-mode auto"')
        url = served(a.model)
        try:
            rpath, rec = ((a.recipe, recipes.load(a.recipe)) if a.recipe else recipes.find(a.model))
        except ValueError as error:
            p.error(str(error))
        launch = recipes.probe(url)
        config = model_config(a.suite, a.model, url, a.runtime)
        config.update({'recipe': (Path(rpath).name if rpath else None), 'recipe_hash': recipes.fingerprint(rec),
                       'request': (rec or {}).get('request'), 'engine': launch['engine'],
                       'engine_version': launch['version'], 'server_cmd': launch['cmdline'],
                       'server_settings': launch['server_settings'], 'chat_template': launch['chat_template']})
        same = comparable(rows, a.model, config)
        refs = comparable(rows, a.against, config, against=True) if a.against else []
        if a.against and not refs:
            print(f'record: no kept {a.suite} run for {a.against} with this prompt and suite; record it first',
                  file=sys.stderr)
            return 2
        prev = same[-1] if same else None
        log = Path(tempfile.mkdtemp(prefix='bench-requests-')) / 'requests.jsonl'
        result, runs = model_result(a.suite, a.model, a.repeat, url, recipes.request_env(rec, log))
        sent, failed = recipes.sent(log), recipes.failure_faults(log)
        shutil.rmtree(log.parent, ignore_errors=True)
        why = recipes.verify(rec, launch, a.model) + (recipes.request_faults(rec, sent) if rec else []) + failed
        if rec and a.suite not in rec.get('suites', [a.suite]):
            why.append(f'{Path(rpath).name} holds the settings for {", ".join(rec["suites"])}, not for {a.suite}')
        result['config'] = config
        result['sent'] = sent  # every distinct request setting the tools sent, beside the config it should match
        result['verified'] = not why
        result['unverified'] = why
        bad, known = model_regressions(result, prev, refs[-1] if refs else None, a.max_slowdown, a.suite)
        if a.notes:
            result['notes'] = a.notes
    else:
        prev = base_result(a.suite, a.base) if a.base else (rows[-1] if rows else None)
        data, proc = run_suite(a.suite, phase='this tree')
        result = tool_result(data)
        bad, known = tool_regressions(result, prev, kind == 'strict')
        if proc.returncode not in (0, 1):
            bad.append(f'suite exited {proc.returncode}: ' + proc.stderr.strip()[-300:])
    record = {'suite': a.suite, 'date': datetime.date.today().isoformat(),
              'commit': git('rev-parse', '--short', 'HEAD').decode().strip(), 'tree': tree_fingerprint(),
              'suite_hash': suite_hash(a.suite), **result}
    record['setup'] = setup_stamp(a.setup, result.get('ram_gb'), a.model if kind == 'model' else None,
                                  a.runtime if kind == 'model' else None)
    if a.base:
        record['base'] = prev['commit']
    record['regressions'] = bad
    if bad and a.accept:
        record['accepted'] = {'reason': a.accept}
    if not a.no_save:
        HISTORY.mkdir(parents=True, exist_ok=True)
        if runs is not None:  # keep every answer for review
            out = answers_path(record, a.suite, a.model)
            with out.open('x') as f:  # never overwrite an earlier run's answers
                f.write(json.dumps(runs, indent=1))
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
            why = c['skipped'] if isinstance(c['skipped'], str) else 'tool missing on this machine'
            print(f'skipped ({why}): {name}')
    for b in bad:
        print(('ACCEPTED ' if a.accept else 'REGRESSION ') + b, file=sys.stderr)
    new = [b for b in bad if 'no earlier pass' in b]
    worse = len(bad) - len(new)
    said = ([f'{worse} got worse'] if worse else []) + ([f'{len(new)} never passed yet'] if new else [])
    live.session_end(f"passed {result['passed']} of {result['total']}; " +
                     ((', '.join(said) + (' (accepted)' if a.accept else '')) if bad else 'no regressions') +
                     ('' if a.no_save else f'; saved to {shown(path)}'))
    if not a.no_save and not os.environ.get('BENCH_NO_REPORT'):
        try:
            import report
            print(report.guidance(*report.write()))
        except Exception as error:  # the advice page must never fail a benchmark run
            print(f'report: not written ({error})', file=sys.stderr)
    if kind == 'model' and not record.get('verified'):
        print('UNVERIFIED config, no promotion verdict:\n  ' + '\n  '.join(record.get('unverified') or []),
              file=sys.stderr)
        if a.against:
            return 2
    return 0 if not bad or a.accept else 1


if __name__ == '__main__':
    sys.exit(main())
