#!/usr/bin/env python3
"""A quick no: is this model worth the full suites? 49 cases, one request at a time, about 5 minutes on a good setup.

    ASK_MODEL=ID python3 benchmarks/quick.py                      # the model on the usual local servers
    LOCAL_LLM_URL=URL AGENTIC_EYES_URL=URL ASK_MODEL=ID python3 benchmarks/quick.py
    python3 benchmarks/quick.py --text-only                       # a model without eyes: questions and web tasks

It runs 16 click targets, 8 screens, 12 hard questions, 5 clips and 8 web tasks, and stops as soon as the model has missed
more than it may. A pass only means "run the full suites" (`record.py hard`, `ui-hard`, `eyes`, `clicks`, `video`): with so
few cases it can reject a weak model but never rank two good ones. Exit status 0: worth it, 1: rejected, 2: could not run.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
SUITES = (('clicks', ['eyes/clicks.py', '--quick'], 16), ('eyes', ['eyes/run.py', '--tier', 'harder'], 13),
          ('hard', ['hard/run.py', '--quick', '--case-seconds', '120'], 12), ('video', ['eyes/video.py', '--quick'], 5),
          ('ui-hard', ['ui/run.py', '--hard', '--only', 'harder:'], 8))
TEXT = ('hard', 'ui-hard')
MAY_MISS = .25  # of all cases


def run(name, argv, folder, seed):
    """The suite's result; None when it could not run (no server, a missing tool)."""
    out = Path(folder) / f'{name}.json'
    proc = subprocess.run([sys.executable, str(HERE / argv[0]), *argv[1:], *([] if name == 'ui-hard' else ['--seed', seed]), '--json-out', str(out)], capture_output=True, text=True)
    if not out.is_file():
        print(proc.stderr.strip()[-600:], file=sys.stderr)
        return None
    return json.loads(out.read_text())


def not_ready(text_only):
    """Why nothing can be measured, or None. Without this a server that is down looks like a model that fails everything."""
    sys.path.insert(0, str(HERE.parent / 'bin'))
    import eyes_client
    import llm_client
    model = os.environ.get('ASK_MODEL')
    for what, url in (('questions', llm_client.base_url()), *([] if text_only else [('screenshots', eyes_client.eyes_url())])):
        listed = llm_client.served_models(url, timeout=5)
        if not listed:
            return f'no model server answers for {what} at {url}'
        if model and not any(m == model or m.startswith(model + ':') for m in listed):  # some servers add :think or :no-think
            return f'the server for {what} at {url} does not have {model}; it has {", ".join(listed[:3])}'
    return None


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--text-only', action='store_true')
    ap.add_argument('--all', action='store_true', help='do not stop when the model is already rejected')
    ap.add_argument('--seed', default='1', help='other numbers, names and places; use a new one to time a model, because servers answer a repeated '
                    'question from their cache (the web tasks have no seed)')
    ap.add_argument('--json-out')
    a = ap.parse_args(argv)
    why = not_ready(a.text_only)
    if why:
        print(f'no verdict: {why}', file=sys.stderr)
        return 2
    suites = [s for s in SUITES if not a.text_only or s[0] in TEXT]
    planned = sum(n for _, _, n in suites)
    allowed, missed, done, start = int(planned * MAY_MISS), [], 0, time.time()
    with tempfile.TemporaryDirectory(prefix='quick-') as folder:
        for name, args, count in suites:
            data = run(name, args, folder, a.seed)
            ran = [c for c in (data or {}).get('cases', []) if not c.get('skipped')]
            if len(ran) != count:  # fewer cases would make the limit mean something else
                print(f'{name}: {len(ran)} of {count} cases ran, so there is no verdict', file=sys.stderr)
                return 2
            broken = [c['error'] for c in ran if c.get('error')]
            if len(broken) > 1:
                print(f'no verdict: {len(broken)} {name} cases ended in an error, first: {broken[0]}', file=sys.stderr)
                return 2
            bad = [f"{name}: {c['name']}" for c in ran if not c['ok']]
            missed += bad
            done += count
            print(f"{name:8} {count - len(bad)}/{count}  {data['seconds']:.0f} s" + ''.join(f'\n    missed {b}' for b in bad), flush=True)
            if len(missed) > allowed and not a.all:
                break
    seconds, ok = round(time.time() - start), len(missed) <= allowed
    print(f"{'worth the full suites' if ok else 'REJECTED'}: missed {len(missed)} of {done} cases run ({planned} planned, at most {allowed} may be missed), {seconds} s")
    if a.json_out:
        Path(a.json_out).write_text(json.dumps({'ok': ok, 'missed': missed, 'ran': done, 'planned': planned, 'allowed': allowed, 'seconds': seconds}))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
