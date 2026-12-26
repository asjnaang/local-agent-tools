#!/usr/bin/env python3
"""agentic-leaks: keep personal and machine details out of git, in any repository. Stdlib only.

    agentic-leaks                      # staged changes (paths, added lines, binaries) in the current repo
    agentic-leaks --message FILE       # a commit message (commit-msg hook)
    agentic-leaks --files              # every tracked file at HEAD
    agentic-leaks --history            # every added line and message in all refs (before a push)
    agentic-leaks install-hooks        # pre-commit + commit-msg hooks for this repo (never overwrites others)
    agentic-leaks uninstall-hooks

What it finds: home paths, emails, private keys and tokens; identifiers of THIS machine derived at run
time (home folder, full name, account name unless a common word, hostnames, serial number, Mac model,
chip, git email unless a noreply address); a private author or committer email on the commit
itself (checked before each commit and in --history); your private terms, one regex per line in
$PRIVATE_TERMS_FILE or ~/.config/local-agent-tools/private-terms.txt (names, accounts, folder layout).
A private repo may allow its own private terms (stay blocked elsewhere): `git config --add agentic-leaks.allowterm TERM`.
Lines a private repo must keep (e.g. required `Where:` lines) can be allowed per repo, never committed:
`git config --add agentic-leaks.ignoreline REGEX`.
Staged binaries are blocked unless under a folder in `git config --get-all agentic-leaks.allow`;
anything under temp/, outputs/ or artifacts/ (plus `agentic-leaks.localonly`) is blocked as local-only.
Nothing about you is stored in the repository. Findings print file:line and the rule, never the text.
Exit 1 on a finding, 2 outside a git repository.
"""
import getpass
import os
from pathlib import Path
import re
import socket
import subprocess
import sys

COMMON_ACCOUNTS = {'user', 'admin', 'root', 'runner', 'test', 'dev', 'mac', 'home', 'guest', 'ubuntu', 'box', 'oai'}
_GENERIC = '|'.join(sorted(COMMON_ACCOUNTS))  # service and CI accounts (/home/runner/, /home/box/, the ChatGPT sandbox's /home/oai/) are not personal
PATTERNS = {
    'home path': r'/(?:Users/(?!Shared/|<you>|<owner>|you/|\$|\{)|home/(?!(?:' + _GENERIC + r')/|<you>|<owner>|\$))[A-Za-z0-9._-]+/',
    'email': r'(?<![\w.+-])(?!git@)[\w.+-]+@(?!users\.noreply\.github\.com|example\.(?:com|org|invalid)|anthropic\.com)'
             r'[A-Za-z0-9-]+\.(?!(?:md|py|json|txt|sh|js|cjs|ts|toml|ya?ml|lock)\b)[A-Za-z.]{2,}',
    'private key': r'-----BEGIN (?:RSA |OPENSSH |EC |DSA )?PRIVATE KEY-----',
    # Newer key families (lengths and suffixes follow gitleaks' rules, MIT): they can end in '-' or '_', so they end
    # with (?![\w-]) rather than \b, which fails before a quote after such a key.
    'token': r'\b(?:ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|sk-[A-Za-z0-9]{32,}|xox[abp]-[A-Za-z0-9-]{10,}|AKIA[0-9A-Z]{16})\b'
             r'|\b(?:sk-ant-(?:api03|admin01)-[\w-]{93}AA|sk-(?:proj|svcacct|admin)-[\w-]{58,74}T3BlbkFJ[\w-]{58,74}'
             r'|AIza[\w-]{35}|[sr]k_(?:live|prod)_[A-Za-z0-9]{10,99}|hf_[A-Za-z]{34}|glpat-[\w-]{20}|glpat-[\w-]{27,300}\.[0-9a-z]{9}'
             r'|xoxe-\d-[A-Za-z0-9]{146})(?![\w-])',
}
LOCAL_ONLY = ('temp/', 'outputs/', 'artifacts/')
MARKER = '# agentic-leaks hook'
# Files that define the patterns themselves: their public patterns would match their own source.
SELF_NAMES = ('agentic_leaks.py', 'test_public_hygiene.py', 'test_agentic_leaks.py')


def run(*argv, cwd=None):
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=20, cwd=cwd).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ''


def private_terms():
    path = Path(os.environ.get('PRIVATE_TERMS_FILE') or Path.home() / '.config/local-agent-tools/private-terms.txt')
    try:
        return [line.strip() for line in path.read_text().splitlines() if line.strip() and not line.startswith('#')]
    except OSError:
        return []


def machine_terms():
    """(label, regex) for identifiers of the machine running this check."""
    serial = re.findall(r'"IOPlatformSerialNumber" = "([^"]+)"', run('ioreg', '-rd1', '-c', 'IOPlatformExpertDevice'))
    found = {
        'home folder': str(Path.home()),
        'full name': run('id', '-F'),
        'hostname': socket.gethostname().split('.')[0],
        'local hostname': run('scutil', '--get', 'LocalHostName'),
        'computer name': run('scutil', '--get', 'ComputerName'),
        'serial number': serial[0] if serial else '',
        'Mac model identifier': run('sysctl', '-n', 'hw.model'),
        'chip': run('sysctl', '-n', 'machdep.cpu.brand_string'),
    }
    account = getpass.getuser()
    if account.lower() not in COMMON_ACCOUNTS:
        found['account name'] = account
    email = run('git', 'config', 'user.email')
    if email and not email.endswith('noreply.github.com'):
        found['git email'] = email
    return [(label, r'(?<![\w-])' + re.escape(value) + r'(?![\w-])') for label, value in found.items()
            if value and len(value) >= 4 and value.lower() not in COMMON_ACCOUNTS]


def rules(allowed_terms=()):
    out = [(label, re.compile(rx)) for label, rx in PATTERNS.items()]
    out += [(f'private term {i}', re.compile(t, re.I)) for i, t in enumerate(private_terms(), 1)
            if t not in allowed_terms]  # a private repo may name itself; others may not
    out += [(label, re.compile(rx, re.I)) for label, rx in machine_terms()]
    return out


IGNORE = []  # per-repo line patterns (`git config --add agentic-leaks.ignoreline REGEX`), set in main()


def scan(where, text, compiled, problems, public=True):
    if IGNORE:  # blank out allowed lines, keeping line numbers
        text = '\n'.join('' if any(rx.search(l) for rx in IGNORE) else l for l in text.split('\n'))
    for label, rx in compiled:
        if not public and label in PATTERNS:
            continue
        for match in rx.finditer(text):
            problems.append(f'{where}:{text.count(chr(10), 0, match.start()) + 1}: {label}')


def config_list(root, key):
    return tuple(v.rstrip('/') + '/' for v in run('git', 'config', '--get-all', key, cwd=root).splitlines() if v)


def staged(root, compiled):
    problems = []
    allowed = config_list(root, 'agentic-leaks.allow')
    local_only = LOCAL_ONLY + config_list(root, 'agentic-leaks.localonly')
    names = subprocess.run(['git', 'diff', '--cached', '--name-only', '--diff-filter=ACMR', '-z'], cwd=root,
                           capture_output=True, text=True).stdout
    for name in filter(None, names.split('\0')):
        if name.startswith(local_only):
            problems.append(f'{name}: local-only folder; results, logs and builds stay out of git')
            continue
        scan(f'{name} (path)', name, compiled, problems)
        blob = subprocess.run(['git', 'show', f':{name}'], cwd=root, capture_output=True).stdout
        if b'\0' in blob[:4096]:
            if not name.startswith(allowed):
                problems.append(f'{name}: binary file (screenshot, capture, build?); allow a fixture folder with '
                                f'`git config --add agentic-leaks.allow DIR`')
            continue
        diff = subprocess.run(['git', 'diff', '--cached', '-U0', '--no-color', '--', name], cwd=root,
                              capture_output=True, text=True).stdout
        added = '\n'.join(l[1:] for l in diff.splitlines() if l.startswith('+') and not l.startswith('+++'))
        scan(name, added, compiled, problems, public=Path(name).name not in SELF_NAMES)
    return problems


def tracked(root, compiled):
    problems = []
    allowed = config_list(root, 'agentic-leaks.allow')
    for name in filter(None, run('git', 'ls-files', '-z', cwd=root).split('\0')):
        path = Path(root) / name
        data = path.read_bytes() if path.is_file() else b''
        if b'\0' in data[:4096]:
            if not name.startswith(allowed):
                problems.append(f'{name}: binary file outside the allowed folders')
            continue
        scan(name, data.decode('utf-8', 'replace'), compiled, problems, public=Path(name).name not in SELF_NAMES)
    return problems


def history(root, compiled):
    problems = []
    log = subprocess.run(['git', 'log', '--all', '-p', '--no-color', '-U0', '--format=@@commit %h%n%ae%n%ce%n%B'], cwd=root,
                         capture_output=True, text=True, errors='replace').stdout
    commit, name, chunk = '?', '(message)', []

    def flush():
        if chunk:
            scan(f'{commit} {name}', '\n'.join(chunk), compiled, problems, public=Path(name).name not in SELF_NAMES)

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


def hooks(root, install):
    hooks_dir = Path(run('git', 'rev-parse', '--git-path', 'hooks', cwd=root))
    hooks_dir = hooks_dir if hooks_dir.is_absolute() else Path(root) / hooks_dir
    hooks_dir.mkdir(parents=True, exist_ok=True)
    me = Path(__file__).resolve()
    for hook, args in (('pre-commit', ''), ('commit-msg', ' --message "$1"')):
        path = hooks_dir / hook
        ours = path.is_file() and MARKER in path.read_text(errors='replace')
        if not install:
            if ours:
                path.unlink()
                print(f'removed {hook}')
            continue
        if path.exists() and not ours:
            print(f'skip {hook}: {path} exists and is not ours; add this line to it:\n'
                  f'  python3 "{me}"{args} || exit 1')
            continue
        # The installed command brings its own Python; the script alone restarts itself on 3.13 or newer.
        path.write_text(f'#!/bin/sh\n{MARKER}\ntool="$HOME/.local/bin/agentic-leaks"\n'
                        f'[ ! -x "$tool" ] || exec "$tool"{args}\nexec python3 "{me}"{args}\n')
        path.chmod(0o755)
        print(f'installed {hook}')
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] in (['-h'], ['--help']):
        print(__doc__)
        return 0
    root = run('git', 'rev-parse', '--show-toplevel')
    if not root:
        print('agentic-leaks: not inside a git repository', file=sys.stderr)
        return 2
    if argv[:1] in (['install-hooks'], ['uninstall-hooks']):
        return hooks(root, argv[0] == 'install-hooks')
    compiled = rules(set(run('git', 'config', '--get-all', 'agentic-leaks.allowterm', cwd=root).splitlines()))
    IGNORE[:] = [re.compile(rx) for rx in run('git', 'config', '--get-all', 'agentic-leaks.ignoreline', cwd=root).splitlines() if rx]
    if '--message' in argv:
        problems = []
        text = Path(argv[argv.index('--message') + 1]).read_text(errors='replace')
        scan('commit message', '\n'.join(l for l in text.splitlines() if not l.startswith('#')), compiled, problems)
    elif '--history' in argv:
        problems = history(root, compiled)
    elif '--files' in argv:
        problems = tracked(root, compiled)
    else:
        problems = staged(root, compiled)
        emails = [run('git', 'var', v, cwd=root).partition('<')[2].partition('>')[0]
                  for v in ('GIT_AUTHOR_IDENT', 'GIT_COMMITTER_IDENT')]
        scan('commit email (git config user.email)', '\n'.join(emails), compiled, problems)
    if problems:
        print('agentic-leaks: personal or machine details would enter git:', file=sys.stderr)
        for p in problems[:60]:
            print('  ' + p, file=sys.stderr)
        if len(problems) > 60:
            print(f'  ... {len(problems) - 60} more', file=sys.stderr)
        print('Replace them with generic placeholders (~/..., "the owner"); see the leak-check skill.', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    import python_floor
    python_floor.ensure()
    sys.exit(main())
