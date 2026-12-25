#!/usr/bin/env python3
"""Which model suits the UI agents on this Mac? The same UI tasks through each model that is set up here.

    python3 benchmarks/ui/compare.py             # the quick tasks, twice per model: a few minutes each
    python3 benchmarks/ui/compare.py --full      # every web and Mac task
    python3 benchmarks/ui/compare.py --keep-free 25   # warn when less memory than this stays free

Every local model server that answers is tested (scripts/local-sidekick.sh, LM Studio, Ollama). To compare two
sidekick engines, run it once with each. Shows passes, time and the lowest free memory seen. Downloads nothing,
starts no service of its own and changes no setting. A gap of one or two tasks between two runs is noise.
Python 3.9 compatible.
"""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / 'bin'))
import llm_client  # noqa: E402


def setups():
    """{label: environment for the agents} for the model on each local server that answers."""
    found = {}
    for server in llm_client.servers():
        for model in server['models'] if len(server['models']) == 1 else [llm_client.pick_model('agent', url=server['url'])]:
            found[model] = {'LOCAL_LLM_URL': server['url'], 'ASK_MODEL': model}
    return found


def free_percent():
    out = subprocess.run(['memory_pressure', '-Q'], capture_output=True, text=True).stdout
    found = re.search(r'percentage: (\d+)', out)
    return int(found[1]) if found else None


def run_once(env, full):
    """One pass of the suite with ENV; its summary plus the lowest free memory seen, or None when nothing ran."""
    low, done = [], threading.Event()

    def watch():
        while not done.wait(3):
            low.append(free_percent())
    thread = threading.Thread(target=watch, daemon=True)
    thread.start()
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / 'out.json'
        try:
            subprocess.run([sys.executable, str(HERE / 'run.py'), '--json-out', str(out),
                            *([] if full else ['--quick', '--driver', 'web', '--driver', 'mac'])],
                           env={**os.environ, **env})
        finally:
            done.set()
            thread.join()
        result = json.loads(out.read_text()) if out.is_file() else None
    if result:
        result['low_free'] = min([x for x in low if x is not None], default=None)
    return result


def table(results):
    """Text: one row per model, then every task that not all models passed every time."""
    wide = max(len(m) for m in results)
    lines = [f"{'model':<{wide}}  passed  time per run  lowest free memory"]
    tasks = {}
    for model, runs in results.items():
        cases = [c for r in runs for c in r['cases'] if not c.get('skipped')]
        for c in cases:
            tasks.setdefault(c['name'], {}).setdefault(model, []).append(bool(c['ok']))
        low = [r['low_free'] for r in runs if r.get('low_free') is not None]
        lines.append(f"{model:<{wide}}  {sum(bool(c['ok']) for c in cases)}/{len(cases)}  "
                     f"{sum(r['seconds'] for r in runs) / len(runs):.0f} s  {f'{min(low)}%' if low else '?'}")
    differ = {name: by for name, by in tasks.items() if not all(all(v) for v in by.values())}
    if differ:
        width = max(map(len, differ))
        lines += ['', 'Tasks not passed every time (columns in the order above):']
        lines += [f"{name:<{width}}  " + '  '.join(f"{sum(by.get(m, []))}/{len(by.get(m, []))}" for m in results)
                  for name, by in differ.items()]
    return '\n'.join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--full', action='store_true', help='every web and Mac task instead of the quick ones')
    ap.add_argument('--repeat', type=int, default=2, help='passes per model (default 2; one run proves little)')
    ap.add_argument('--keep-free', type=int, default=20, help='warn below this percentage of free memory')
    args = ap.parse_args()
    found = setups()
    if not found:
        print('No local model server answers. Set one up with scripts/local-sidekick.sh setup.', file=sys.stderr)
        return 2
    results = {}
    for model, env in found.items():
        for n in range(args.repeat):
            print(f'== {model}, run {n + 1} of {args.repeat}', flush=True)
            result = run_once(env, args.full)
            if result and result['total']:
                results.setdefault(model, []).append(result)
    if not results:
        print('No task could run; see the skip reasons above.', file=sys.stderr)
        return 2
    print('\n' + table(results))
    for model, runs in results.items():
        low = [r['low_free'] for r in runs if r.get('low_free') is not None]
        if low and min(low) < args.keep_free:
            print(f'\n{model}: only {min(low)}% of memory stayed free, less than the {args.keep_free}% asked for.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
