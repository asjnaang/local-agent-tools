#!/usr/bin/env python3
"""Write benchmarks/search/cases.json: search queries nobody wrote for search, taken from this repo's history.

Each case is one commit under bin/ or scripts/ that changed one to three Python functions which still exist at
REV (default HEAD). The query is the commit subject without a leading "Area: " label; the targets are those
functions as `path::qualified.name`. Functions named `main` are dropped as targets (a CLI change touches them for
flags, not behaviour), and a commit whose only target was `main` is dropped. Rerunning at the same REV writes the
same file.

    python3 benchmarks/search/make_cases.py [--rev REV] [--out FILE]
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from defs import python_defs  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
CORPUS = ('bin', 'scripts')
HUNK = re.compile(r'^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@', re.M)
LABEL = re.compile(r'^[^:]{1,40}:\s+')


def git(*args):
    return subprocess.run(['git', '-C', str(ROOT), *args], capture_output=True, text=True, check=True).stdout


def changed_functions(commit):
    changed = set()
    for path in git('show', '--format=', '--name-only', '--diff-filter=d', commit, '--', *CORPUS).split():
        if not path.endswith('.py'):
            continue
        defs = python_defs(git('show', f'{commit}:{path}'))
        diff = git('show', '--format=', '-U0', commit, '--', path)
        for match in HUNK.finditer(diff):
            start, count = int(match.group(1)), int(match.group(2) or 1)
            if not count:
                continue  # a pure deletion touches no line of the new file
            changed |= {(path, name) for name, first, last in defs if first <= start + count - 1 and start <= last}
    return changed


def cases(rev):
    alive = {}
    out = []
    for line in git('log', '--no-merges', '--format=%h\t%s', rev, '--', *CORPUS).splitlines():
        commit, subject = line.split('\t', 1)
        changed = changed_functions(commit)
        for path in {p for p, _ in changed} - set(alive):
            try:
                alive[path] = {name for name, _, _ in python_defs(git('show', f'{rev}:{path}'))}
            except subprocess.CalledProcessError:
                alive[path] = set()  # the file is gone at REV
        targets = sorted(f'{p}::{n}' for p, n in changed if n in alive[p] and n != 'main')
        if not targets or len(changed) > 4 or len(targets) > 3:
            continue
        out.append({'commit': commit, 'query': LABEL.sub('', subject), 'targets': targets})
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--rev', default='HEAD')
    parser.add_argument('--out', default=str(Path(__file__).with_name('cases.json')))
    args = parser.parse_args()
    rev = git('rev-parse', '--short', args.rev).strip()
    found = cases(rev)
    Path(args.out).write_text(json.dumps({'generated_at': rev, 'cases': found}, indent=1) + '\n')
    print(f'{len(found)} cases from history up to {rev} -> {args.out}')


if __name__ == '__main__':
    main()
