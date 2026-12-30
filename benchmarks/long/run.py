#!/usr/bin/env python3
"""Long jobs for the local model, run by the shipped agentic-long loop and scored by tests the model never sees.

    python3 benchmarks/long/run.py [--only bugs|ledger|when] [--minutes 25] [--keep DIR] [--json-out FILE]
    python3 benchmarks/record.py long --model ID          # 10 to 40 minutes; for model choices, not for every change

bugs: a small shop package that differs from its README in many places while its visible tests pass.
ledger: a command line program built from a written specification.
when: a scheduler whose specification differs from cron in small ways. It took the place of bugs, which every good model finishes; bugs runs with --only.
A job counts as passed only when every hidden test passes; "score" shows how close it came. Each folder holds the start,
the goal, the hidden tests and a reference solution, which tests/test_long_suite.py proves. The hidden tests and the
reference are out of the model's reach (the sandbox refuses to read this folder). macOS only.
"""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE.parent), str(ROOT / 'bin')]
import live  # noqa: E402
import llm_client  # noqa: E402

spec = importlib.util.spec_from_file_location('local_long_agent', ROOT / 'scripts/local-long-agent.py')
agent = importlib.util.module_from_spec(spec)
spec.loader.exec_module(agent)
JOBS = sorted(p.parent.name for p in HERE.glob('*/goal.txt'))
USUAL = ('ledger', 'when')
open_profile = agent.profile


def closed_profile(folder):
    return open_profile(folder) + f'(deny file-read* (subpath {json.dumps(str(HERE))}))'


def score(job, folder):
    """(passed, total, names of failed tests). Warnings are off: they print inside the result lines and hid every pass once."""
    total = len(re.findall(r'^\s+def test', (HERE / job / 'hidden.py').read_text(), re.M))
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / 'work'
        shutil.copytree(folder, work)
        shutil.copy(HERE / job / 'hidden.py', work / 'hidden_test.py')
        try:
            run = subprocess.run([sys.executable, '-W', 'ignore', '-m', 'unittest', '-v', 'hidden_test'], cwd=work,
                                 capture_output=True, text=True, timeout=180)
        except subprocess.TimeoutExpired:
            return 0, total, ['the hidden tests did not end in 180 s']
    rows = re.findall(r'^(test\w+) .*?\.\.\. (ok|FAIL|ERROR)', run.stderr, re.M | re.S)
    if len(rows) != total:
        return 0, total, [f'only {len(rows)} of {total} hidden tests reported: ' + run.stderr.strip()[-200:]]
    return sum(r == 'ok' for _, r in rows), total, [name for name, r in rows if r != 'ok']


def work(job, minutes, keep=None):
    url = llm_client.base_url()
    model = llm_client.pick_model('agent', url=url)
    used = {'tokens': 0, 'cut_off': 0, 'longest_prompt': 0}

    def chat(messages):
        reply = llm_client.chat(messages, model, url=url, max_tokens=6000, timeout=1200, job='long')
        used['tokens'] += reply['usage'].get('completion_tokens', 0)
        used['cut_off'] += reply['finish_reason'] == 'length'
        used['longest_prompt'] = max(used['longest_prompt'], reply['usage'].get('prompt_tokens', 0))
        return reply
    agent.profile = closed_profile
    with tempfile.TemporaryDirectory(prefix='long-') as tmp:
        folder = Path(tmp).resolve() / job
        shutil.copytree(HERE / job / 'start', folder)
        started = time.monotonic()
        with (Path(keep) / f'{job}.log' if keep else Path(os.devnull)).open('w') as log:
            try:
                end, turns = agent.work(folder, (HERE / job / 'goal.txt').read_text(), None, minutes, 80, log, chat,
                                        limit=agent.history_for(model, url))
            except (OSError, ValueError) as error:
                end, turns = f'error: {error}'[:200], 0
        seconds = round(time.monotonic() - started)
        shutil.rmtree(folder / '.long-tmp', ignore_errors=True)
        passed, total, failed = score(job, folder)
        if keep:
            shutil.copytree(folder, Path(keep) / job, dirs_exist_ok=True)
    return {'name': f'long: {job}', 'tier': 'hard', 'kind': 'long', 'ok': passed == total, 'score': f'{passed}/{total}',
            'missing': failed, 'seconds': seconds, 'turns': turns, 'end': end, **used}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--only', choices=JOBS)
    ap.add_argument('--minutes', type=float, default=25)
    ap.add_argument('--keep', help='folder for the log and the finished work of each job')
    ap.add_argument('--json-out')
    a = ap.parse_args()
    if not shutil.which('sandbox-exec'):
        ap.error('needs the macOS sandbox')
    if a.keep:
        Path(a.keep).mkdir(parents=True, exist_ok=True)
    jobs = [a.only] if a.only else USUAL
    live.phase_start('long', [f'long: {j}' for j in jobs])
    rows, start = [], time.time()
    for job in jobs:
        live.item_start(f'long: {job}')
        rows.append(work(job, a.minutes, a.keep))
        r = rows[-1]
        live.item_end(r['name'], 'pass' if r['ok'] else 'fail', r['seconds'], r['score'])
        print(f"{'ok  ' if r['ok'] else 'FAIL'} {r['seconds']:>5} {r['name']}  {r['score']} in {r['turns']} turns, {r['end']}"
              + (f"; missed {', '.join(r['missing'])}" if r['missing'] else ''), flush=True)
    passed, seconds = sum(r['ok'] for r in rows), round(time.time() - start)
    checks = [sum(int(r['score'].split('/')[k]) for r in rows) for k in (0, 1)]
    print(f'passed={passed}/{len(rows)} hidden_checks={checks[0]}/{checks[1]} seconds={seconds}')
    live.phase_end(f'passed {passed} of {len(rows)} in {seconds} s')
    if a.json_out:
        Path(a.json_out).write_text(json.dumps({'passed': passed, 'total': len(rows), 'skipped': 0, 'seconds': seconds, 'cases': rows}))
    return 0 if passed == len(rows) else 1


if __name__ == '__main__':
    sys.exit(main())
