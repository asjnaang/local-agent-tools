#!/usr/bin/env python3
"""Block commits that leak personal or machine details. Python 3.9+, standard library only.

    python3 scripts/check-leaks.py --staged          # pre-commit: added lines and paths in the index
    python3 scripts/check-leaks.py --message FILE    # commit-msg: the message being committed
    python3 scripts/check-leaks.py --history         # audit: every added line and message in all refs

Checks the public patterns of tests/test_public_hygiene.py (home paths, emails, keys, tokens), the
private terms in ~/.config/local-agent-tools/private-terms.txt, and identifiers of THIS machine
derived at run time: home folder, full name, account name (unless a common word), hostnames, serial
number, Mac model identifier, chip, and the git email (unless a noreply address). Nothing about you is
stored in the repo. Also blocks staged binaries outside the allowed fixture folders and anything
under temp/, outputs/ or artifacts/. Prints file:line and the rule, never the matched text. Exit 1 on
a finding. Bypassing with --no-verify is for false positives only: fix the pattern, not the rule.
"""
import getpass
import importlib.util
import os
from pathlib import Path
import re
import socket
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
COMMON_ACCOUNTS = {'user', 'admin', 'root', 'runner', 'test', 'dev', 'mac', 'home', 'guest', 'ubuntu'}
LOCAL_ONLY = ('temp/', 'outputs/', 'artifacts/', 'benchmarks/history/')
SELF = {'scripts/check-leaks.py', 'tests/test_public_hygiene.py'}


def run(*argv):
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ''


def machine_terms():
    """(label, regex) for identifiers of the machine running this check."""
    found = {
        'home folder': str(Path.home()),
        'full name': run('id', '-F'),
        'hostname': socket.gethostname().split('.')[0],
        'local hostname': run('scutil', '--get', 'LocalHostName'),
        'computer name': run('scutil', '--get', 'ComputerName'),
        'serial number': next(iter(re.findall(r'"IOPlatformSerialNumber" = "([^"]+)"',
                                              run('ioreg', '-rd1', '-c', 'IOPlatformExpertDevice'))), ''),
        'Mac model identifier': run('sysctl', '-n', 'hw.model'),
        'chip': run('sysctl', '-n', 'machdep.cpu.brand_string'),
    }
    account = getpass.getuser()
    if account.lower() not in COMMON_ACCOUNTS:
        found['account name'] = account
    email = run('git', 'config', 'user.email')
    if email and not email.endswith('noreply.github.com'):
        found['git email'] = email
    terms = []
    for label, value in found.items():
        if value and len(value) >= 4 and value.lower() not in COMMON_ACCOUNTS:
            terms.append((label, r'(?<![\w-])' + re.escape(value) + r'(?![\w-])'))
    return terms


def rules():
    spec = importlib.util.spec_from_file_location('hygiene', ROOT / 'tests/test_public_hygiene.py')
    hygiene = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hygiene)
    out = [(label, re.compile(rx)) for label, rx in hygiene.PATTERNS.items()]
    out += [(f'private term {i}', re.compile(t, re.I)) for i, t in enumerate(hygiene.private_terms(), 1)]
    out += [(label, re.compile(rx, re.I)) for label, rx in machine_terms()]
    return out, hygiene.BINARY_DIRS


def scan(where, text, compiled, problems, skip_public=False):
    for label, rx in compiled:
        if skip_public and not (label.startswith('private') or label in MACHINE_LABELS):
            continue
        for match in rx.finditer(text):
            line = text.count('\n', 0, match.start()) + 1
            problems.append(f'{where}:{line}: {label}')


MACHINE_LABELS = {'home folder', 'full name', 'hostname', 'local hostname', 'computer name', 'serial number',
                  'Mac model identifier', 'chip', 'account name', 'git email'}


def staged(compiled, binary_dirs):
    problems = []
    names = run('git', '-C', str(ROOT), 'diff', '--cached', '--name-only', '--diff-filter=ACMR', '-z')
    for name in filter(None, names.split('\0')):
        if name.startswith(LOCAL_ONLY):
            problems.append(f'{name}: local-only folder; results, logs and builds stay out of git')
            continue
        scan(f'{name} (path)', name, compiled, problems)
        blob = subprocess.run(['git', '-C', str(ROOT), 'show', f':{name}'], capture_output=True).stdout
        if b'\0' in blob[:4096]:
            if not name.startswith(binary_dirs):
                problems.append(f'{name}: binary file outside the allowed fixture folders (screenshots, captures?)')
            continue
        diff = subprocess.run(['git', '-C', str(ROOT), 'diff', '--cached', '-U0', '--no-color', '--', name],
                              capture_output=True, text=True).stdout
        added = '\n'.join(line[1:] for line in diff.splitlines() if line.startswith('+') and not line.startswith('+++'))
        scan(name, added, compiled, problems, skip_public=name in SELF)
    return problems


def history(compiled):
    problems = []
    log = subprocess.run(['git', '-C', str(ROOT), 'log', '--all', '-p', '--no-color', '-U0', '--format=@@commit %h%n%B'],
                         capture_output=True, text=True, errors='replace').stdout
    commit, name, chunk = '?', '(message)', []

    def flush():
        if chunk:
            scan(f'{commit} {name}', '\n'.join(chunk), compiled, problems, skip_public=name in SELF)

    for line in log.splitlines():
        if line.startswith('@@commit '):
            flush()
            commit, name, chunk = line.split()[1], '(message)', []
        elif line.startswith('diff --git '):
            flush()
            name, chunk = line.split(' b/', 1)[-1], []
        elif line.startswith('+') and not line.startswith('+++'):
            chunk.append(line[1:])
        elif name == '(message)':
            chunk.append(line)
    flush()
    return sorted(set(problems))


def main():
    compiled, binary_dirs = rules()
    if '--message' in sys.argv:
        problems = []
        text = Path(sys.argv[sys.argv.index('--message') + 1]).read_text(errors='replace')
        scan('commit message', '\n'.join(l for l in text.splitlines() if not l.startswith('#')), compiled, problems)
    elif '--history' in sys.argv:
        problems = history(compiled)
    else:
        problems = staged(compiled, binary_dirs)
    if problems:
        print('check-leaks: personal or machine details would enter git:', file=sys.stderr)
        for p in problems[:60]:
            print('  ' + p, file=sys.stderr)
        print('Remove them (or add a generic placeholder). See CONTRIBUTING.md, rule 2.', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
